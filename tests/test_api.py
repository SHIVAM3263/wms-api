import os
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthToken, Role, User
from warehouse.models import Movement, OccupancySnapshot, Pallet, Shuttle

PASSWORD = "Correct-Horse-42x"


def make_user(username, role):
    user = User(username=username, role=role)
    user.set_password(PASSWORD)
    user.save()
    return user


class Base(TestCase):
    def setUp(self):
        cache.clear()  # login throttle state lives in the local-memory cache
        self.admin = make_user("admin1", Role.ADMIN)
        self.auditor = make_user("auditor1", Role.AUDITOR)
        self.tech = make_user("tech1", Role.TECHNICIAN)

    def client_for(self, user):
        client = APIClient()
        res = client.post("/api/auth/login/", {"username": user.username, "password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        client.credentials(HTTP_AUTHORIZATION=f"Token {res.json()['token']}")
        return client

    def load(self, client, **overrides):
        body = {"pallet_number": "T-1", "barcode": "BC-0001", "product_name": "Widgets",
                "quantity": 10, "location": "B2"}
        body.update(overrides)
        return client.post("/api/operations/load/", body, format="json")


class AuthTests(Base):
    def test_health_is_public(self):
        self.assertEqual(APIClient().get("/health/").status_code, 200)

    def test_api_requires_auth(self):
        self.assertEqual(APIClient().get("/api/warehouse/").status_code, 401)

    def test_bad_password_and_inactive_user_get_same_error(self):
        res = APIClient().post("/api/auth/login/", {"username": "tech1", "password": "nope"}, format="json")
        self.assertEqual(res.status_code, 401)
        self.tech.is_active = False
        self.tech.save()
        res2 = APIClient().post("/api/auth/login/", {"username": "tech1", "password": PASSWORD}, format="json")
        self.assertEqual(res2.status_code, 401)
        self.assertEqual(res.json()["detail"], res2.json()["detail"])

    def test_only_digest_of_token_is_stored(self):
        res = APIClient().post("/api/auth/login/", {"username": "tech1", "password": PASSWORD}, format="json")
        key = res.json()["token"]
        self.assertFalse(AuthToken.objects.filter(digest=key).exists())
        self.assertEqual(AuthToken.objects.filter(user=self.tech).count(), 1)

    def test_logout_revokes_only_this_session(self):
        a, b = self.client_for(self.tech), self.client_for(self.tech)
        self.assertEqual(a.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(a.get("/api/auth/me/").status_code, 401)
        self.assertEqual(b.get("/api/auth/me/").status_code, 200)

    def test_login_is_throttled(self):
        from rest_framework.settings import api_settings
        c = APIClient()
        limit = int(api_settings.DEFAULT_THROTTLE_RATES["login"].split("/")[0])
        codes = [c.post("/api/auth/login/", {"username": "x", "password": "y"}, format="json").status_code
                 for _ in range(limit + 1)]
        self.assertEqual(codes[-1], 429)

    def test_expired_token_rejected(self):
        client = self.client_for(self.tech)
        AuthToken.objects.update(created=timezone.now() - timedelta(hours=13))
        self.assertEqual(client.get("/api/auth/me/").status_code, 401)


class PermissionTests(Base):
    def test_all_roles_can_view_map_pallets_and_shuttle(self):
        for user in (self.admin, self.auditor, self.tech):
            c = self.client_for(user)
            for url in ("/api/warehouse/", "/api/pallets/", "/api/shuttle/"):
                self.assertEqual(c.get(url).status_code, 200, (user.role, url))

    def test_auditor_cannot_load_or_unload(self):
        c = self.client_for(self.auditor)
        self.assertEqual(self.load(c).status_code, 403)
        self.assertEqual(c.post("/api/operations/unload/", {"location": "B2"}, format="json").status_code, 403)
        self.assertFalse(Pallet.objects.exists())

    def test_technician_cannot_view_dashboard_or_users(self):
        c = self.client_for(self.tech)
        self.assertEqual(c.get("/api/dashboard/").status_code, 403)
        self.assertEqual(c.get("/api/movements/").status_code, 403)
        self.assertEqual(c.get("/api/users/").status_code, 403)

    def test_auditor_cannot_manage_users(self):
        c = self.client_for(self.auditor)
        self.assertEqual(c.get("/api/users/").status_code, 403)
        res = c.post("/api/users/", {"username": "x", "password": PASSWORD, "role": "technician"}, format="json")
        self.assertEqual(res.status_code, 403)

    def test_admin_can_do_everything(self):
        c = self.client_for(self.admin)
        self.assertEqual(self.load(c).status_code, 201)
        self.assertEqual(c.get("/api/dashboard/").status_code, 200)
        self.assertEqual(c.get("/api/users/").status_code, 200)


class LoadUnloadTests(Base):
    def setUp(self):
        super().setUp()
        self.c = self.client_for(self.tech)

    def test_load_then_unload_round_trip(self):
        res = self.load(self.c, pallet_number=" pl-77 ", barcode="abc-123")
        self.assertEqual(res.status_code, 201, res.content)
        pallet = res.json()["pallet"]
        self.assertEqual((pallet["pallet_number"], pallet["barcode"], pallet["location"]), ("PL-77", "ABC-123", "B2"))
        cell = next(l for l in self.c.get("/api/warehouse/").json()["locations"] if l["code"] == "B2")
        self.assertEqual(cell["pallet"]["id"], pallet["id"])

        res = self.c.post("/api/operations/unload/", {"location": "B2", "pallet_id": pallet["id"]}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        cell = next(l for l in self.c.get("/api/warehouse/").json()["locations"] if l["code"] == "B2")
        self.assertIsNone(cell["pallet"])
        self.assertEqual(list(Movement.objects.order_by("id").values_list("kind", flat=True)), ["load", "unload"])
        self.assertEqual(Pallet.objects.get().status, "unloaded")  # kept for audit

    def test_cannot_load_into_transfer_point_or_unknown_or_occupied_location(self):
        self.assertEqual(self.load(self.c, location="A1").status_code, 409)
        self.assertEqual(self.load(self.c, location="F9").status_code, 409)
        self.assertEqual(self.load(self.c).status_code, 201)
        res = self.load(self.c, pallet_number="T-2", barcode="BC-0002")
        self.assertEqual(res.status_code, 409)
        self.assertIn("location", res.json()["errors"])

    def test_duplicate_in_stock_pallet_number_and_barcode_rejected(self):
        self.assertEqual(self.load(self.c).status_code, 201)
        res = self.load(self.c, location="C3", pallet_number="t-1", barcode="BC-9999")
        self.assertEqual(res.status_code, 409)
        self.assertIn("pallet_number", res.json()["errors"])
        res = self.load(self.c, location="C3", pallet_number="T-9", barcode="bc-0001")
        self.assertIn("barcode", res.json()["errors"])

    def test_pallet_number_reusable_after_unload(self):
        p = self.load(self.c).json()["pallet"]
        self.c.post("/api/operations/unload/", {"location": "B2", "pallet_id": p["id"]}, format="json")
        self.assertEqual(self.load(self.c, location="C3").status_code, 201)

    def test_field_validation(self):
        cases = [
            {"quantity": 0}, {"quantity": -1}, {"quantity": 100001}, {"quantity": "abc"}, {"quantity": 1.5},
            {"quantity": True}, {"pallet_number": ""}, {"pallet_number": "has space"}, {"barcode": "12"},
            {"product_name": "   "}, {"location": ""},
        ]
        for case in cases:
            res = self.load(self.c, **case)
            self.assertEqual(res.status_code, 400, case)
            self.assertIn(next(iter(case)), res.json()["errors"], case)
        self.assertFalse(Pallet.objects.exists())

    def test_unload_empty_and_transfer_point(self):
        self.assertEqual(self.c.post("/api/operations/unload/", {"location": "B2"}, format="json").status_code, 409)
        self.assertEqual(self.c.post("/api/operations/unload/", {"location": "A1"}, format="json").status_code, 409)

    def test_unload_refuses_when_location_holds_a_different_pallet(self):
        first = self.load(self.c).json()["pallet"]
        self.c.post("/api/operations/unload/", {"location": "B2", "pallet_id": first["id"]}, format="json")
        self.load(self.c, pallet_number="T-2", barcode="BC-0002")
        res = self.c.post("/api/operations/unload/", {"location": "B2", "pallet_id": first["id"]}, format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(Pallet.objects.filter(status="in_stock").count(), 1)

    def test_operations_blocked_when_shuttle_unavailable(self):
        Shuttle.objects.update(status="maintenance")
        res = self.load(self.c)
        self.assertEqual(res.status_code, 503)
        self.assertIn("maintenance", res.json()["detail"])

    def test_db_constraint_backstops_race(self):
        """Simulate a request that passed the pre-checks while another committed first."""
        self.load(self.c)
        with mock.patch("warehouse.services.Pallet.objects.filter") as filt:
            filt.return_value.exists.return_value = False
            res = self.load(self.c, pallet_number="T-2", barcode="BC-0002")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(Pallet.objects.count(), 1)

    def test_operation_records_todays_snapshot(self):
        self.load(self.c)
        snap = OccupancySnapshot.objects.get(date=timezone.now().date())
        self.assertEqual((snap.occupied, snap.free, snap.source), (1, 23, "recorded"))


class UserAdminTests(Base):
    def setUp(self):
        super().setUp()
        self.c = self.client_for(self.admin)

    def test_create_user_and_login(self):
        res = self.c.post("/api/users/", {"username": "newtech", "password": PASSWORD, "role": "technician"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        res = APIClient().post("/api/auth/login/", {"username": "newtech", "password": PASSWORD}, format="json")
        self.assertEqual(res.json()["user"]["role"], "technician")

    def test_create_validation(self):
        bad = [
            {"username": "tech1", "password": PASSWORD, "role": "technician"},  # duplicate
            {"username": "TECH1", "password": PASSWORD, "role": "technician"},  # case-insensitive dup
            {"username": "u2", "password": "short", "role": "technician"},
            {"username": "u3", "password": "has whitespace inside", "role": "technician"},
            {"username": "u4", "password": PASSWORD, "role": "admin"},  # not assignable
        ]
        for body in bad:
            self.assertEqual(self.c.post("/api/users/", body, format="json").status_code, 400, body)

    def test_deactivate_revokes_sessions_immediately(self):
        tech_client = self.client_for(self.tech)
        res = self.c.patch(f"/api/users/{self.tech.id}/", {"is_active": False}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(tech_client.get("/api/warehouse/").status_code, 401)

    def test_role_change_applies(self):
        self.c.patch(f"/api/users/{self.auditor.id}/", {"role": "technician"}, format="json")
        self.assertEqual(self.load(self.client_for(self.auditor)).status_code, 201)

    def test_reset_password(self):
        new = "Another-Secret-99"
        res = self.c.post(f"/api/users/{self.tech.id}/set-password/", {"password": new}, format="json")
        self.assertEqual(res.status_code, 204)
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "tech1", "password": PASSWORD}, format="json").status_code, 401)
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "tech1", "password": new}, format="json").status_code, 200)

    def test_admin_accounts_protected(self):
        self.assertEqual(self.c.patch(f"/api/users/{self.admin.id}/", {"is_active": False}, format="json").status_code, 403)
        self.assertEqual(self.c.post(f"/api/users/{self.admin.id}/set-password/", {"password": "Xyz-1234567890"}, format="json").status_code, 403)


ENV = {
    "EVAL_ADMIN_USERNAME": "demo_admin", "EVAL_ADMIN_PASSWORD": "admin-pass-123456",
    "EVAL_AUDITOR_USERNAME": "demo_auditor", "EVAL_AUDITOR_PASSWORD": "auditor-pass-123456",
    "EVAL_TECHNICIAN_USERNAME": "demo_technician", "EVAL_TECHNICIAN_PASSWORD": "tech-pass-1234567",
}


class SeedAndHistoryTests(TestCase):
    @mock.patch.dict(os.environ, ENV)
    def test_seed_is_idempotent_and_preserves_other_data(self):
        call_command("seed_demo", stdout=open(os.devnull, "w"))
        other = make_user("someone", Role.AUDITOR)
        pallets = Pallet.objects.count()
        with mock.patch.dict(os.environ, {"EVAL_TECHNICIAN_PASSWORD": "changed-pass-12345"}):
            call_command("seed_demo", stdout=open(os.devnull, "w"))
        self.assertEqual(User.objects.filter(username__startswith="demo_").count(), 3)
        self.assertTrue(User.objects.filter(pk=other.pk).exists())
        self.assertEqual(Pallet.objects.count(), pallets)
        self.assertTrue(User.objects.get(username="demo_technician").check_password("changed-pass-12345"))

    @mock.patch.dict(os.environ, ENV)
    def test_history_is_seven_days_with_live_today_and_matches_seed(self):
        call_command("seed_demo", stdout=open(os.devnull, "w"))
        c = APIClient()
        token = c.post("/api/auth/login/", {"username": "demo_auditor", "password": ENV["EVAL_AUDITOR_PASSWORD"]}, format="json").json()["token"]
        c.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        data = c.get("/api/dashboard/").json()
        history = data["history"]
        self.assertEqual(len(history), 7)
        self.assertEqual(history[-1]["source"], "live")
        self.assertEqual(history[-1]["occupied"], data["summary"]["occupied"])
        self.assertTrue(all(h["occupied"] + h["free"] == 24 for h in history))
        # Yesterday's sample value equals current stock because nothing happened today.
        self.assertEqual(history[-2]["occupied"], data["summary"]["occupied"])

    def test_history_carries_forward_days_without_snapshots(self):
        today = timezone.now().date()
        OccupancySnapshot.objects.create(date=today - timedelta(days=10), occupied=5, free=19, source="recorded")
        OccupancySnapshot.objects.create(date=today - timedelta(days=3), occupied=8, free=16, source="recorded")
        from warehouse.views import occupancy_history
        h = occupancy_history()
        self.assertEqual([d["occupied"] for d in h], [5, 5, 5, 8, 8, 8, 0])
        self.assertEqual(h[0]["source"], "carried_forward")
