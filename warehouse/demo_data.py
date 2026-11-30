"""Deterministic synthetic demo data (no real products, people or companies).

Every entry: (pallet_number, barcode, product, quantity, location,
load_days_ago, load_hour, unload_days_ago | None, unload_hour | None).
Times are UTC on the day `n` days before the seed date. Pallets with an
unload entry are historical: they appear in the movement log and the sample
history but are not in stock any more.
"""

DEMO_PALLETS = [
    # Stock that has been in the warehouse since before the 7-day chart window.
    ("PLT-1001", "4006381333931", "Bottled water 500 ml x24", 60, "B1", 10, 8, None, None),
    ("PLT-1002", "5012345678900", "Copy paper A4, 5 reams", 40, "C1", 10, 9, None, None),
    ("PLT-1003", "7311041013663", "Hex bolts M8, box of 200", 25, "D1", 9, 10, None, None),
    ("PLT-1004", "8710398503968", "Canned tomatoes 400 g", 96, "E1", 9, 14, 3, 11),
    ("PLT-1005", "4902430737356", "LED bulbs E27 9 W", 120, "A2", 8, 9, None, None),
    ("PLT-1006", "3045320094084", "Flat-pack cardboard boxes", 300, "B2", 8, 15, 5, 10),
    ("PLT-1007", "0796435120017", "Rice 5 kg bags", 48, "C2", 8, 16, None, None),
    # Activity inside the chart window.
    ("PLT-1008", "6001087340052", "Motor oil 5 L", 32, "D2", 6, 9, None, None),
    ("PLT-1009", "9310055536333", "Laundry detergent 3 L", 36, "E2", 6, 11, 2, 15),
    ("PLT-1010", "8001120876453", "Ceramic floor tiles 30x30", 70, "A3", 5, 8, None, None),
    ("PLT-1011", "5449000000996", "Sparkling water 1.5 L x6", 80, "B3", 5, 13, None, None),
    ("PLT-1012", "4015000961547", "Garden hose 25 m", 20, "C3", 4, 10, None, None),
    ("PLT-1013", "7622210449283", "Breakfast cereal 750 g", 64, "D3", 4, 14, 1, 9),
    ("PLT-1014", "8711700853157", "Paint, white, 10 L", 30, "E3", 3, 9, None, None),
    ("PLT-1015", "0049000006346", "Plastic crates 40 L", 50, "A4", 3, 13, None, None),
    ("PLT-1016", "5701234567893", "Cable ties 300 mm", 500, "B4", 2, 10, None, None),
    ("PLT-1017", "4260123450013", "Work gloves, size L", 144, "C4", 2, 16, None, None),
    ("PLT-1018", "3017620422003", "Hazelnut spread 400 g", 72, "D4", 1, 11, None, None),
    ("PLT-1019", "8410076472823", "Olive oil 1 L", 60, "E4", 1, 14, None, None),
]
