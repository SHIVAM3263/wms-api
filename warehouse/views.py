from datetime import timedelta

from django.db import connection
from django.db.models import Count, Min, Sum
from django.http import JsonResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import CanOperateStock, CanViewDashboard

from . import services
from .exceptions import ServiceUnavailable
from .models import (
    COLUMNS,
    Location,
    LocationKind,
    Movement,
    MovementKind,
    OccupancySnapshot,
    Pallet,
    PalletStatus,
    Shuttle,
)
from .serializers import (
    LoadSerializer,
    LocationStateSerializer,
    MovementSerializer,
    PalletSerializer,
    ShuttleSerializer,
    UnloadSerializer,
)

HISTORY_DAYS = 7


def health(request):
    """Unauthenticated readiness probe: process up and database reachable."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # pragma: no cover - only when the DB is down
        return JsonResponse({"status": "error", "database": "unreachable"}, status=503)
    return JsonResponse({"status": "ok"})


def _summary() -> dict:
    total = services.storage_capacity()
    occupied = services.occupied_count()
    return {"total": total, "occupied": occupied, "free": total - occupied}


def _in_stock():
    return Pallet.objects.filter(status=PalletStatus.IN_STOCK).select_related("location", "loaded_by")


class WarehouseView(APIView):
    """Full map state; the UI polls this endpoint."""

    def get(self, request):
        occupancy = {p.location_id: p for p in _in_stock()}
        locations = Location.objects.all()
        last = Movement.objects.order_by("-id").values("id", "created_at").first()
        return Response({
            "locations": LocationStateSerializer(locations, many=True, context={"occupancy": occupancy}).data,
            "summary": _summary(),
            "last_movement_id": last["id"] if last else None,
            "last_movement_at": last["created_at"] if last else None,
            "server_time": timezone.now(),
        })


class PalletListView(APIView):
    def get(self, request):
        status_filter = request.query_params.get("status", PalletStatus.IN_STOCK)
        qs = Pallet.objects.select_related("location", "loaded_by", "unloaded_by")
        if status_filter in PalletStatus.values:
            qs = qs.filter(status=status_filter)
        q = request.query_params.get("q", "").strip()
        if q:
            from django.db.models import Q
            qs = qs.filter(
                Q(pallet_number__icontains=q) | Q(barcode__icontains=q) | Q(product_name__icontains=q)
                | Q(location__code__iexact=q)
            )
        try:
            limit = max(1, min(int(request.query_params.get("limit", 100)), 500))
        except ValueError:
            limit = 100
        return Response(PalletSerializer(qs.order_by("-loaded_at")[:limit], many=True).data)


class PalletDetailView(APIView):
    def get(self, request, pk: int):
        pallet = Pallet.objects.select_related("location", "loaded_by", "unloaded_by").filter(pk=pk).first()
        if pallet is None:
            return Response({"detail": "Pallet not found.", "code": "not_found"}, status=404)
        data = PalletSerializer(pallet).data
        data["movements"] = MovementSerializer(pallet.movements.select_related("location", "shuttle"), many=True).data
        return Response(data)


class LoadView(APIView):
    permission_classes = [CanOperateStock]

    def post(self, request):
        serializer = LoadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        pallet = services.load_pallet(
            request.user,
            services.LoadRequest(
                pallet_number=d["pallet_number"], barcode=d["barcode"], product_name=d["product_name"],
                quantity=d["quantity"], location_code=d["location"],
            ),
        )
        return Response(
            {"pallet": PalletSerializer(pallet).data, "summary": _summary(),
             "message": f"Pallet {pallet.pallet_number} transferred from A1 to {pallet.location.code}."},
            status=status.HTTP_201_CREATED,
        )


class UnloadView(APIView):
    permission_classes = [CanOperateStock]

    def post(self, request):
        serializer = UnloadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        pallet = services.unload_pallet(request.user, d["location"], d.get("pallet_id"))
        return Response({
            "pallet": PalletSerializer(pallet).data, "summary": _summary(),
            "message": f"Pallet {pallet.pallet_number} returned from {pallet.location.code} to A1 and left stock.",
        })


class ShuttleView(APIView):
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise ServiceUnavailable("No shuttle is configured.")
        data = ShuttleSerializer(shuttle).data
        data["operations_today"] = Movement.objects.filter(
            shuttle=shuttle, created_at__date=timezone.now().date()
        ).count()
        return Response(data)


class MovementListView(APIView):
    permission_classes = [CanViewDashboard]

    def get(self, request):
        qs = Movement.objects.select_related("location", "pallet", "shuttle")
        kind = request.query_params.get("kind")
        if kind in MovementKind.values:
            qs = qs.filter(kind=kind)
        try:
            limit = max(1, min(int(request.query_params.get("limit", 50)), 200))
        except ValueError:
            limit = 50
        return Response(MovementSerializer(qs[:limit], many=True).data)


def occupancy_history(days: int = HISTORY_DAYS) -> list[dict]:
    """One value per UTC day for the last `days` days, oldest first.

    - today: live current occupancy (source "live");
    - a past day with a snapshot: that day's end-of-day value ("recorded"/"sample");
    - a past day without a snapshot: no operation happened, so occupancy equals
      the previous day's value ("carried_forward"); null if there is no earlier data.
    """
    today = timezone.now().date()
    start = today - timedelta(days=days - 1)
    total = services.storage_capacity()
    snapshots = {s.date: s for s in OccupancySnapshot.objects.filter(date__gte=start, date__lt=today)}
    previous = OccupancySnapshot.objects.filter(date__lt=start).order_by("-date").first()
    carry = previous.occupied if previous else None

    series = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        if day == today:
            occupied, source = services.occupied_count(), "live"
        elif day in snapshots:
            occupied, source = snapshots[day].occupied, snapshots[day].source
        else:
            occupied, source = carry, "carried_forward" if carry is not None else "no_data"
        carry = occupied if occupied is not None else carry
        series.append({
            "date": day.isoformat(),
            "occupied": occupied,
            "free": total - occupied if occupied is not None else None,
            "total": total,
            "source": source,
        })
    return series


class DashboardView(APIView):
    permission_classes = [CanViewDashboard]

    def get(self, request):
        now = timezone.now()
        stock = _in_stock()
        agg = stock.aggregate(total_quantity=Sum("quantity"), oldest=Min("loaded_at"),
                              products=Count("product_name", distinct=True))
        summary = _summary()
        summary["occupancy_percent"] = round(100 * summary["occupied"] / summary["total"], 1) if summary["total"] else 0

        per_column = []
        storage = Location.objects.filter(kind=LocationKind.STORAGE)
        occupied_ids = set(stock.values_list("location_id", flat=True))
        for col in COLUMNS:
            cells = [loc for loc in storage if loc.column == col]
            per_column.append({
                "column": col,
                "capacity": len(cells),
                "occupied": sum(1 for loc in cells if loc.id in occupied_ids),
            })

        today_moves = Movement.objects.filter(created_at__date=now.date())
        products = (
            stock.values("product_name").annotate(pallets=Count("id"), quantity=Sum("quantity"))
            .order_by("-pallets", "product_name")[:10]
        )
        return Response({
            "generated_at": now,
            "summary": summary,
            "stock": {
                "total_quantity": agg["total_quantity"] or 0,
                "distinct_products": agg["products"] or 0,
                "oldest_loaded_at": agg["oldest"],
            },
            "today": {
                "loads": today_moves.filter(kind=MovementKind.LOAD).count(),
                "unloads": today_moves.filter(kind=MovementKind.UNLOAD).count(),
            },
            "per_column": per_column,
            "top_products": list(products),
            "history": occupancy_history(),
            "history_definition": (
                "Each past day shows storage occupancy at the end of that UTC day (after its last "
                "load/unload). Days without operations carry the previous value forward. Today shows "
                "live occupancy. Seeded sample days are marked 'sample'."
            ),
        })
