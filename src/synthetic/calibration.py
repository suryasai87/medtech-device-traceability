"""Every tunable of the synthetic world (CONTRACT §3). Nothing else in the repo hard-codes a world constant.

The generator (``generate.py`` + ``stories.py`` + ``telemetry_sim.py``) is deterministic for a given numpy version
(pinned: numpy 2.3.5 / pandas 2.3.3 / pyarrow 18.1.0). All organisations, people, devices, suppliers, plants and
patients are fictional. The pipeline and the jobs import the analytical thresholds from here too (SPC, complaint
signals, device health, ML features, streaming alert rules) so a number has exactly one definition.
"""
from __future__ import annotations

import datetime as _dt

SEED = 20261209
WINDOW_START = _dt.date(2025, 1, 1)
WINDOW_END = _dt.date(2026, 12, 7)              # last day with source activity
AS_OF = _dt.datetime(2026, 12, 8, 0, 0, 0, tzinfo=_dt.timezone.utc)
AS_OF_ISO = "2026-12-08T00:00:00Z"
AS_OF_DATE = _dt.date(2026, 12, 8)

# ------------------------------------------------------------------------------------------------- telemetry window
TELEMETRY_START = _dt.date(2026, 8, 10)
TELEMETRY_END = _dt.date(2026, 12, 7)           # inclusive: 120 days
TELEMETRY_INTERVAL_H = 6
FLEET_SIZE = {"IP400": 2400, "PP20": 1500, "CM7": 1500, "VT3": 600}   # exactly 6,000 monitored devices
TELEMETRY_DUPLICATE_RATE = 0.01                 # exact duplicate messages (same messageId) re-sent by gateways
GATEWAYS_PER_COUNTRY = 4

# ------------------------------------------------------------------------------------------------- organisation
PLANTS = {
    "PLT-US1": {"name": "Plant US-1 (Minnesota)", "country": "US", "lines": ["US1-L1", "US1-L2"]},
    "PLT-IE1": {"name": "Plant IE-1 (Galway)", "country": "IE", "lines": ["IE1-L1", "IE1-L2"]},
    "PLT-PR1": {"name": "Plant PR-1 (Puerto Rico)", "country": "US", "lines": ["PR1-L1", "PR1-L2"]},
}
DCS = {"DC-US-MEM": ["NA", "LATAM"], "DC-NL-VNL": ["EU", "UK", "CH"], "DC-SG-SIN": ["APAC"]}

# code, family, us_class, eu_class, connected, plant, {line: weight}, lot size range, finished lots, mfg cycle days,
# shelf life years, serial prefix, GTIN item references (one per variant)
PRODUCTS = {
    "IP400": dict(family="Volumetric Infusion Pump IP-400", us_class="II", eu_class="IIb", connected=True,
                  plant="PLT-US1", lines={"US1-L1": 0.8, "US1-L2": 0.2}, lot_size=(120, 220), lots=58, cycle_days=6,
                  shelf_years=10, serial_prefix="IP4", variants=["01", "02"]),
    "VT3": dict(family="Portable Ventilator VT-3", us_class="II", eu_class="IIb", connected=True,
                plant="PLT-US1", lines={"US1-L2": 1.0}, lot_size=(20, 30), lots=50, cycle_days=4,
                shelf_years=10, serial_prefix="VT3", variants=["01", "02"]),
    "PP20": dict(family="Insulin Patch Pump PP-20", us_class="II", eu_class="IIb", connected=True,
                 plant="PLT-IE1", lines={"IE1-L2": 0.72, "IE1-L1": 0.28}, lot_size=(100, 160), lots=135, cycle_days=7,
                 shelf_years=3, serial_prefix="PP2", variants=["01", "02"]),
    "CM7": dict(family="Wearable Cardiac Monitor CM-7", us_class="II", eu_class="IIa", connected=True,
                plant="PLT-IE1", lines={"IE1-L1": 1.0}, lot_size=(80, 140), lots=120, cycle_days=5,
                shelf_years=5, serial_prefix="CM7", variants=["01", "02"]),
    "TK9": dict(family="Total Knee Tibial Tray TK-9 (implant)", us_class="III", eu_class="III", connected=False,
                plant="PLT-PR1", lines={"PR1-L1": 1.0}, lot_size=(40, 60), lots=135, cycle_days=5,
                shelf_years=5, serial_prefix="TK9", variants=["S3", "S5"]),
    "SS60": dict(family="Powered Surgical Stapler SS-60", us_class="II", eu_class="IIa", connected=False,
                 plant="PLT-PR1", lines={"PR1-L2": 1.0}, lot_size=(50, 80), lots=78, cycle_days=6,
                 shelf_years=5, serial_prefix="SS6", variants=["01", "02"]),
}
# GTIN-14 = indicator 0 + GS1 restricted-circulation prefix 29 (never a real company) + 10-digit reference + check
GTIN_PREFIX = "029"

FIRMWARE_SHIPPED = {   # product -> [(from date, version)] — version shipped from manufacturing at that date
    "IP400": [(_dt.date(2024, 1, 1), "4.1.3"), (_dt.date(2025, 9, 1), "4.2.0"), (_dt.date(2026, 3, 2), "4.2.1"),
              (_dt.date(2026, 10, 1), "4.3.0")],
    "VT3": [(_dt.date(2024, 1, 1), "1.9.2"), (_dt.date(2026, 2, 2), "1.9.4")],
    "PP20": [(_dt.date(2024, 1, 1), "2.4.1"), (_dt.date(2026, 1, 12), "2.5.0")],
    "CM7": [(_dt.date(2024, 1, 1), "3.7.2"), (_dt.date(2026, 11, 23), "3.8.1")],
    "SS60": [(_dt.date(2024, 1, 1), "5.0.4"), (_dt.date(2026, 4, 6), "5.1.0")],
}
# Over-the-air updates of MONITORED devices: product, version, rollout start, rollout days, share of eligible fleet
OTA = [
    ("IP400", "4.3.0", _dt.date(2026, 10, 1), 30, 0.60),
    ("CM7", "3.8.0", _dt.date(2026, 9, 15), 14, 0.70),
    ("CM7", "3.8.1", _dt.date(2026, 11, 21), 12, 0.85),   # only devices on 3.8.0 (FSN-2026-011 correction)
]
CELL_IMBALANCE_FIRMWARE = ("IP400", "4.3.0")          # metrics.cell_imbalance_mv appears with this firmware

SUPPLIERS = [  # id, name (fictional), country, city
    ("SUP-VOLT", "Voltacell Energy", "KR", "Cheongju"),
    ("SUP-ALTI", "Alpine Titanium", "CH", "Chur"),
    ("SUP-QUIL", "Quillon Microsystems", "US", "Austin"),
    ("SUP-PRES", "Presivo Sensors", "DE", "Dresden"),
    ("SUP-KINE", "Kinetra Motion", "JP", "Nagano"),
    ("SUP-VANT", "Vantor Moldings", "IE", "Athlone"),
    ("SUP-GLAC", "Glacierline Polymers", "SE", "Lund"),
    ("SUP-STER", "Sterivale Packaging", "NL", "Eindhoven"),
    ("SUP-ORDW", "Ordwell Electrodes", "GB", "Leeds"),
    ("SUP-MERI", "Meridale Cells", "JP", "Osaka"),
    ("SUP-FINE", "Finecanna Medical", "IE", "Cork"),
    ("SUP-BRIG", "Brightforge Precision", "US", "Cleveland"),
    ("SUP-CIRC", "Circuitra Boards", "SG", "Singapore"),
]

# Purchased components (SAP MTART=ROH): material, description, matkl, uom, supplier, lot prefix, lot digits,
# receipt cadence days, CoA characteristic (name, target, sd, lsl, usl)
ROH = [
    ("MAT-CELL-18650", "Li-ion cell 18650 3.5 Ah", "CELL", "EA", "SUP-VOLT", "CL", 5, 30,
     ("internal_resistance_mohm", 38.0, 1.8, 30.0, 45.0)),
    ("MAT-CELL-LP402", "Li-polymer cell LP402 220 mAh", "CELL", "EA", "SUP-MERI", "LC", 5, 28,
     ("capacity_mah", 224.0, 2.5, 210.0, 240.0)),
    ("MAT-CELL-CR123", "Li-ion cell CR123 1.5 Ah", "CELL", "EA", "SUP-MERI", "CR", 5, 42,
     ("capacity_mah", 1520.0, 15.0, 1450.0, 1600.0)),
    ("MAT-MCU-M4", "Microcontroller Cortex-M4", "ELEC", "EA", "SUP-QUIL", "MC", 5, 35,
     ("ate_yield_pct", 99.6, 0.15, 99.0, 100.0)),
    ("MAT-MCU-M0", "Microcontroller Cortex-M0+ low power", "ELEC", "EA", "SUP-QUIL", "MZ", 5, 35,
     ("ate_yield_pct", 99.7, 0.12, 99.0, 100.0)),
    ("MAT-PCB-BARE", "Bare PCB 4-layer FR-4", "ELEC", "EA", "SUP-CIRC", "PB", 5, 28,
     ("impedance_ohm", 50.0, 1.2, 45.0, 55.0)),
    ("MAT-ANT-BLE", "BLE chip antenna", "ELEC", "EA", "SUP-CIRC", "AN", 4, 56,
     ("return_loss_db", -18.0, 1.0, -30.0, -10.0)),
    ("MAT-ACCEL-CM7", "3-axis accelerometer", "ELEC", "EA", "SUP-QUIL", "AC", 4, 56,
     ("noise_ug_rthz", 90.0, 4.0, 60.0, 120.0)),
    ("MAT-DISP-IP400", "TFT display module 4.3 in", "ELEC", "EA", "SUP-CIRC", "DS", 4, 42,
     ("pixel_defects", 0.4, 0.3, 0.0, 3.0)),
    ("MAT-MOTOR-STEP", "Stepper motor 20 mm", "MECH", "EA", "SUP-KINE", "MO", 5, 35,
     ("torque_mnm", 62.0, 1.5, 55.0, 70.0)),
    ("MAT-MOTOR-MICRO", "Micro gear motor 6 mm", "MECH", "EA", "SUP-KINE", "MM", 5, 28,
     ("stall_current_ma", 120.0, 4.0, 100.0, 140.0)),
    ("MAT-MOTOR-DC", "Brushless DC motor 22 mm", "MECH", "EA", "SUP-KINE", "MD", 4, 42,
     ("no_load_rpm", 12000.0, 150.0, 11000.0, 13000.0)),
    ("MAT-BLOWER-VT3", "Ventilator blower assembly", "MECH", "EA", "SUP-KINE", "BL", 4, 42,
     ("max_pressure_kpa", 6.2, 0.1, 5.8, 6.8)),
    ("MAT-PSENS-200", "Pressure sensor 0-200 kPa", "SENS", "EA", "SUP-PRES", "PS", 5, 35,
     ("offset_kpa", 0.0, 0.25, -1.0, 1.0)),
    ("MAT-RES-PP20", "Insulin reservoir 2 ml", "PLAS", "EA", "SUP-VANT", "RS", 5, 21,
     ("volume_ml", 2.00, 0.01, 1.96, 2.04)),
    ("MAT-CANN-PP20", "Soft cannula 6 mm", "PLAS", "EA", "SUP-FINE", "CN", 5, 21,
     ("kink_force_n", 4.2, 0.2, 3.5, 5.0)),
    ("MAT-SEAL-FILM", "Heat-seal film PP-20", "PLAS", "M2", "SUP-STER", "SF", 4, 28,
     ("seal_strength_n_15mm", 9.5, 0.4, 8.0, 12.0)),
    ("MAT-ADH-PP20", "Skin adhesive patch", "PLAS", "EA", "SUP-VANT", "AD", 4, 28,
     ("peel_force_n", 6.0, 0.3, 5.0, 7.5)),
    ("MAT-ELEC-CM7", "Hydrogel ECG electrode set", "PLAS", "EA", "SUP-ORDW", "EL", 5, 21,
     ("impedance_ohm", 180.0, 12.0, 100.0, 250.0)),
    ("MAT-HOUS-IP400", "Housing set IP-400 (PC/ABS)", "PLAS", "EA", "SUP-VANT", "HS", 5, 42,
     ("wall_thickness_mm", 2.50, 0.03, 2.40, 2.60)),
    ("MAT-HOUS-VT3", "Housing set VT-3 (PC/ABS)", "PLAS", "EA", "SUP-VANT", "HV", 4, 56,
     ("wall_thickness_mm", 2.80, 0.03, 2.70, 2.90)),
    ("MAT-HOUS-PP20", "Housing PP-20 (COC)", "PLAS", "EA", "SUP-VANT", "HP", 5, 28,
     ("wall_thickness_mm", 1.20, 0.02, 1.14, 1.26)),
    ("MAT-HOUS-CM7", "Housing CM-7 (PC)", "PLAS", "EA", "SUP-VANT", "HC", 5, 35,
     ("wall_thickness_mm", 1.50, 0.02, 1.44, 1.56)),
    ("MAT-HOUS-SS60", "Handle housing SS-60", "PLAS", "EA", "SUP-VANT", "HH", 4, 42,
     ("wall_thickness_mm", 3.00, 0.04, 2.88, 3.12)),
    ("MAT-STAPLE-60", "Staple cartridge 60 mm", "MECH", "EA", "SUP-BRIG", "SC", 5, 28,
     ("formed_height_mm", 1.50, 0.02, 1.44, 1.56)),
    ("MAT-TI64-BAR", "Titanium Ti-6Al-4V ELI bar (ASTM F136)", "METL", "KG", "SUP-ALTI", "TI", 4, 35,
     ("oxygen_pct", 0.110, 0.006, 0.0, 0.130)),
    ("MAT-UHMWPE-GUR", "UHMWPE GUR 1020 bar", "PLAS", "KG", "SUP-GLAC", "UH", 4, 49,
     ("density_g_cm3", 0.932, 0.002, 0.927, 0.944)),
    ("MAT-POUCH-STER", "Sterile barrier pouch (Tyvek)", "PACK", "EA", "SUP-STER", "PO", 5, 28,
     ("seal_strength_n_15mm", 3.2, 0.15, 2.5, 4.5)),
]
# In-house sub-assemblies (HALB): material, description, lot prefix, bill of materials [(component, qty per unit)]
HALB = [
    ("SA-PCBA-BMS", "BMS board 3S", "PCB", [("MAT-MCU-M0", 1), ("MAT-PCB-BARE", 1)]),
    ("SA-BP-3S", "Battery pack 3S (18650)", "BP", [("MAT-CELL-18650", 3), ("SA-PCBA-BMS", 1)]),
    ("SA-PCBA-IP400", "Main board IP-400", "PCB", [("MAT-MCU-M4", 1), ("MAT-PCB-BARE", 1), ("MAT-ANT-BLE", 1)]),
    ("SA-PCBA-VT3", "Main board VT-3", "PCB", [("MAT-MCU-M4", 1), ("MAT-PCB-BARE", 1), ("MAT-ANT-BLE", 1)]),
    ("SA-PCBA-PP20", "Controller board PP-20", "PCB", [("MAT-MCU-M0", 1), ("MAT-PCB-BARE", 1), ("MAT-ANT-BLE", 1)]),
    ("SA-PCBA-CM7", "Sensor board CM-7", "PCB", [("MAT-MCU-M0", 1), ("MAT-PCB-BARE", 1), ("MAT-ANT-BLE", 1),
                                                 ("MAT-ACCEL-CM7", 1)]),
    ("SA-PCBA-SS60", "Drive board SS-60", "PCB", [("MAT-MCU-M0", 1), ("MAT-PCB-BARE", 1)]),
    ("SA-PUMP-IP400", "Pump mechanism IP-400", "PM", [("MAT-MOTOR-STEP", 1), ("MAT-PSENS-200", 1)]),
    ("SA-PUMP-PP20", "Pump mechanism PP-20", "PM", [("MAT-MOTOR-MICRO", 1), ("MAT-RES-PP20", 1)]),
    ("SA-TRAY-TK9", "Machined tibial tray TK-9", "MT", [("MAT-TI64-BAR", 0.42)]),
]
# Finished-good bill of materials per family
FERT_BOM = {
    "IP400": [("SA-PCBA-IP400", 1), ("SA-BP-3S", 1), ("SA-PUMP-IP400", 1), ("MAT-HOUS-IP400", 1),
              ("MAT-DISP-IP400", 1)],
    "VT3": [("SA-PCBA-VT3", 1), ("SA-BP-3S", 1), ("MAT-BLOWER-VT3", 1), ("MAT-PSENS-200", 1), ("MAT-HOUS-VT3", 1)],
    "PP20": [("SA-PCBA-PP20", 1), ("SA-PUMP-PP20", 1), ("MAT-CELL-LP402", 1), ("MAT-CANN-PP20", 1),
             ("MAT-HOUS-PP20", 1), ("MAT-SEAL-FILM", 0.004), ("MAT-ADH-PP20", 1)],
    "CM7": [("SA-PCBA-CM7", 1), ("MAT-CELL-LP402", 1), ("MAT-ELEC-CM7", 1), ("MAT-HOUS-CM7", 1)],
    "TK9": [("SA-TRAY-TK9", 1), ("MAT-UHMWPE-GUR", 0.08), ("MAT-POUCH-STER", 1)],
    "SS60": [("SA-PCBA-SS60", 1), ("MAT-MOTOR-DC", 1), ("MAT-STAPLE-60", 1), ("MAT-HOUS-SS60", 1),
             ("MAT-CELL-CR123", 2), ("MAT-POUCH-STER", 1)],
}
HALB_LEAD_DAYS = (8, 14)          # sub-assembly built this many days before the finished lot starts
ROH_SAFETY_FACTOR = (1.05, 1.25)   # purchased lot size vs the demand of its cadence window
ROH_LEAD_DAYS = 10                 # receipts land this many days before the first consumption they cover

# ------------------------------------------------------------------------------------------------- markets
COUNTRIES = [  # code, name, region, gdpr_scope, customer weight, cities
    ("US", "United States", "NA", False, 30, ["Minneapolis", "Boston", "Houston", "Seattle", "Atlanta", "Chicago",
                                               "Denver", "Phoenix", "Nashville", "Columbus"]),
    ("CA", "Canada", "NA", False, 4, ["Toronto", "Montreal", "Vancouver", "Calgary"]),
    ("MX", "Mexico", "LATAM", False, 3, ["Mexico City", "Guadalajara", "Monterrey"]),
    ("BR", "Brazil", "LATAM", False, 4, ["Sao Paulo", "Rio de Janeiro", "Belo Horizonte", "Curitiba"]),
    ("GB", "United Kingdom", "UK", True, 7, ["London", "Manchester", "Birmingham", "Glasgow", "Bristol"]),
    ("IE", "Ireland", "EU", True, 2, ["Dublin", "Cork", "Limerick"]),
    ("DE", "Germany", "EU", True, 8, ["Berlin", "Munich", "Hamburg", "Cologne", "Frankfurt", "Leipzig"]),
    ("FR", "France", "EU", True, 6, ["Paris", "Lyon", "Marseille", "Toulouse", "Lille"]),
    ("IT", "Italy", "EU", True, 4, ["Milan", "Rome", "Turin", "Bologna"]),
    ("ES", "Spain", "EU", True, 4, ["Madrid", "Barcelona", "Valencia", "Seville"]),
    ("NL", "Netherlands", "EU", True, 3, ["Amsterdam", "Rotterdam", "Utrecht", "Eindhoven"]),
    ("SE", "Sweden", "EU", True, 2, ["Stockholm", "Gothenburg", "Malmo"]),
    ("CH", "Switzerland", "CH", True, 2, ["Zurich", "Geneva", "Basel"]),
    ("JP", "Japan", "APAC", False, 7, ["Tokyo", "Osaka", "Nagoya", "Fukuoka", "Sapporo"]),
    ("AU", "Australia", "APAC", False, 4, ["Sydney", "Melbourne", "Brisbane", "Perth"]),
    ("IN", "India", "APAC", False, 3, ["Mumbai", "Bengaluru", "Delhi", "Chennai"]),
    ("SG", "Singapore", "APAC", False, 2, ["Singapore"]),
    ("KR", "South Korea", "APAC", False, 3, ["Seoul", "Busan", "Incheon"]),
]
# Countries each family is sold in (regulatory approvals of the fictional portfolio)
PRODUCT_MARKETS = {
    "IP400": None,   # all 18
    "VT3": None,
    "PP20": ["US", "CA", "GB", "IE", "DE", "FR", "IT", "ES", "NL", "SE", "CH", "AU", "JP"],
    "CM7": None,
    "TK9": ["US", "CA", "GB", "IE", "DE", "FR", "IT", "ES", "NL", "CH", "JP", "AU", "KR"],
    "SS60": None,
}
N_CUSTOMERS = 600
CUSTOMER_TYPES = {"HOSP": 0.55, "IDN": 0.10, "DIST": 0.12, "CLIN": 0.23}
N_CONTACTS = 1200
CUSTOMER_NAME_STEMS = ["Alder", "Brookmere", "Calder", "Dunmore", "Elmstead", "Fairmont Vale", "Glenrock", "Hollins",
                       "Ivybridge", "Juniper", "Kestrel", "Linwood", "Marlow", "Northbrook", "Oakhurst", "Pinecrest",
                       "Quarry Hill", "Ravensworth", "Sablewood", "Thornbury", "Upton Grange", "Valemont", "Westbury",
                       "Yarrow", "Ashgrove", "Birchfield", "Coldwater", "Driftwood", "Eastwick", "Foxmoor",
                       "Greystone", "Hawthorne Vale", "Ironbridge", "Kingsmere", "Larkspur", "Millbrook", "Newhaven",
                       "Orchard Park", "Pembrook", "Redcliff", "Silverbirch", "Tamworth Hill", "Wildmoor"]
CUSTOMER_SUFFIX = {"HOSP": ["General Hospital", "University Hospital", "Medical Center", "Regional Hospital",
                            "Memorial Hospital"],
                   "IDN": ["Health System", "Healthcare Network", "Hospital Group"],
                   "DIST": ["MedSupply", "Medical Distribution", "Healthcare Logistics"],
                   "CLIN": ["Clinic", "Surgical Center", "Cardiology Clinic", "Diabetes Center", "Orthopedic Center"]}
FIRST_NAMES = ["Alex", "Maria", "James", "Anna", "Liam", "Sofia", "Noah", "Emma", "Lucas", "Mia", "Ethan", "Chloe",
               "Daniel", "Laura", "Mateo", "Julia", "Oliver", "Elena", "Samuel", "Clara", "Hugo", "Nora", "Leo",
               "Isabel", "Kenji", "Yuki", "Min-jun", "Seo-yeon", "Arjun", "Priya", "Lars", "Ingrid", "Pierre",
               "Camille", "Marco", "Giulia", "Jan", "Femke", "Sean", "Aoife", "Tomas", "Lena"]
LAST_NAMES = ["Smith", "Garcia", "Muller", "Rossi", "Martin", "Silva", "Brown", "Tanaka", "Kim", "Patel",
              "Johansson", "Dubois", "Bianchi", "de Vries", "Murphy", "Schmidt", "Lopez", "Wilson", "Sato", "Lee",
              "Kumar", "Andersson", "Moreau", "Ricci", "Jansen", "Byrne", "Fischer", "Hernandez", "Taylor", "Suzuki",
              "Park", "Singh", "Nilsson", "Laurent", "Romano", "Bakker", "Walsh", "Weber", "Costa", "Clarke"]
CONTACT_TITLES = ["Biomedical Engineering Manager", "Chief Nursing Officer", "Head of Procurement",
                  "Clinical Engineer", "OR Manager", "Materials Manager", "Diabetes Nurse Specialist",
                  "Cardiology Lead", "Orthopaedic Surgeon", "Risk Manager", "Quality Manager"]
COUNTRY_ALIAS_TRAPS = {"GB": ["UK", "gb", "United Kingdom"], "US": ["us", "USA"], "DE": ["de"], "FR": ["fr"],
                       "NL": ["nl"]}
COUNTRY_ALIASES = {"UK": "GB", "UNITED KINGDOM": "GB", "GREAT BRITAIN": "GB", "USA": "US", "U.S.": "US",
                   "UNITED STATES": "US", "DEUTSCHLAND": "DE"}
N_COUNTRY_TRAP_ACCOUNTS = 45

# ------------------------------------------------------------------------------------------------- logistics
SHIP_LAG_DAYS = (7, 45)          # finished-lot end -> goods issue
DELIVERY_ITEMS_PER_LOT = (3, 12)
IN_DC_SHARE = 0.03               # passed units still in stock at a DC at as_of (older lots)
INSTALL_LAG_DAYS = (3, 30)       # capital / patient devices: goods issue -> install / dispense
IMPLANT_LAG_DAYS = (5, 120)      # implants: goods issue -> implant
IMPLANT_SHARE = 0.73             # implants used by as_of (the rest sit in hospital consignment stock)
FINAL_TEST_FAIL_RATE = 0.012

# ------------------------------------------------------------------------------------------------- reference data
FAILURE_MODES = [  # code, description, severity, device_failure (device stops / is returned)
    ("BATT-SHUTDOWN", "Unexpected shutdown on battery power", "HIGH", True),
    ("BATT-LIFE", "Battery runtime shorter than specified", "MEDIUM", False),
    ("OCCL-FAIL", "Occlusion not detected / delivery interrupted", "HIGH", True),
    ("FLOW-INACC", "Delivery flow outside accuracy specification", "MEDIUM", False),
    ("MOTOR-FAIL", "Motor or drive mechanism failure", "HIGH", True),
    ("DISPLAY-FAIL", "Display or user interface failure", "MEDIUM", True),
    ("ALARM-FAIL", "Alarm did not annunciate", "HIGH", True),
    ("BLOWER-FAIL", "Ventilator blower failure", "HIGH", True),
    ("PRES-SENSOR", "Pressure sensor reading out of range", "MEDIUM", True),
    ("LEAK-SEAL", "Reservoir / housing seal leak", "HIGH", True),
    ("ADHESION", "Adhesive patch detached early", "LOW", False),
    ("CANNULA-KINK", "Cannula kinked or occluded at insertion", "MEDIUM", False),
    ("BLE-PAIRING", "Bluetooth pairing / connectivity issue", "LOW", False),
    ("FW-FALSE-ALARM", "False alarm raised by firmware", "MEDIUM", False),
    ("SKIN-IRRIT", "Skin irritation at electrode site", "LOW", False),
    ("LOOSENING", "Aseptic loosening of the implant", "HIGH", False),
    ("FRACTURE", "Implant component fracture", "HIGH", False),
    ("PKG-BREACH", "Sterile packaging breach", "MEDIUM", False),
    ("STAPLE-MALFORM", "Malformed staple line", "HIGH", False),
    ("MISFIRE", "Stapler misfire / incomplete firing", "HIGH", True),
    ("JAM", "Cartridge jam", "MEDIUM", False),
]
DEVICE_FAILURE_MODES = tuple(c for c, _, _, f in FAILURE_MODES if f)
# Baseline complaint profile per family: failure mode -> complaints per 1,000 installed units per year
BASELINE_COMPLAINTS = {
    "IP400": {"BATT-SHUTDOWN": 0.6, "BATT-LIFE": 1.5, "OCCL-FAIL": 1.2, "FLOW-INACC": 1.6, "MOTOR-FAIL": 0.8,
              "DISPLAY-FAIL": 0.9, "ALARM-FAIL": 0.4, "BLE-PAIRING": 1.0},
    "VT3": {"BATT-SHUTDOWN": 0.8, "BLOWER-FAIL": 2.0, "PRES-SENSOR": 2.0, "ALARM-FAIL": 0.8, "BATT-LIFE": 1.5},
    "PP20": {"LEAK-SEAL": 0.45, "OCCL-FAIL": 1.4, "ADHESION": 3.0, "CANNULA-KINK": 2.0, "BLE-PAIRING": 1.5},
    "CM7": {"FW-FALSE-ALARM": 0.8, "SKIN-IRRIT": 2.5, "BATT-LIFE": 1.5, "BLE-PAIRING": 2.0, "ADHESION": 1.0},
    "TK9": {"LOOSENING": 1.4, "FRACTURE": 0.3, "PKG-BREACH": 0.9},
    "SS60": {"STAPLE-MALFORM": 2.5, "MISFIRE": 1.8, "JAM": 2.2, "BATT-LIFE": 1.0},
}
PATIENT_INVOLVEMENT = {"NONE": 0.55, "NO_INJURY": 0.33, "INJURY": 0.10, "SERIOUS_INJURY": 0.02}
MDR_MALFUNCTION_REPORTABLE = 0.35          # NO_INJURY / NONE malfunction complaints judged reportable
REPORT_DUE_DAYS = {"MDR": 30, "MIR": 15}
REPORT_LATE_SHARE = 0.07
ALARM_CODES = [  # code, description, severity, rule_family, products, base rate per reading
    ("E-BAT-201", "Battery voltage low under load", "HIGH", "BATTERY", ("IP400", "VT3"), 0.0008),
    ("E-BAT-205", "Battery low", "MEDIUM", "BATTERY", ("PP20", "CM7"), 0.0015),
    ("E-OCC-110", "Downstream occlusion", "HIGH", "OCCLUSION", ("IP400", "PP20"), 0.0035),
    ("E-AIR-120", "Air in line", "MEDIUM", "OCCLUSION", ("IP400",), 0.0015),
    ("E-PRES-150", "Airway pressure high", "HIGH", "PRESSURE", ("VT3",), 0.0030),
    ("E-LEAD-OFF", "ECG lead off", "MEDIUM", "LEAD", ("CM7",), 0.0050),
    ("E-TEMP-301", "Device over temperature", "HIGH", "THERMAL", ("IP400", "VT3", "PP20", "CM7"), 0.0004),
    ("E-COMM-401", "Gateway connectivity lost", "LOW", "COMMS", ("IP400", "VT3", "PP20", "CM7"), 0.0020),
]
LEAD_OFF_FIRMWARE_MULTIPLIER = {"3.8.0": 6.0}  # S3

# ------------------------------------------------------------------------------------------------- metrics profiles
# product -> metric -> (mean, sd) of the per-device baseline and the per-reading noise sd
METRICS = {
    "IP400": {"battery_v": (11.95, 0.10, 0.06), "battery_soc_pct": (82.0, 6.0, 7.0), "temp_c": (31.0, 0.8, 0.6),
              "motor_current_ma": (182.0, 8.0, 6.0), "pressure_kpa": (32.0, 3.0, 3.5),
              "flow_rate_ml_h": (110.0, 45.0, 0.0), "runtime_on_battery_min": (240.0, 12.0, 6.0),
              "cell_imbalance_mv": (8.0, 2.0, 1.5)},
    "VT3": {"battery_v": (11.90, 0.10, 0.07), "battery_soc_pct": (78.0, 6.0, 8.0), "temp_c": (36.0, 1.0, 0.8),
            "motor_current_ma": (910.0, 30.0, 25.0), "pressure_kpa": (2.1, 0.2, 0.25),
            "runtime_on_battery_min": (300.0, 15.0, 8.0)},
    "PP20": {"battery_v": (3.86, 0.03, 0.03), "battery_soc_pct": (70.0, 8.0, 10.0), "temp_c": (33.2, 0.6, 0.5),
             "motor_current_ma": (46.0, 3.0, 2.5), "pressure_kpa": (21.0, 2.0, 2.0),
             "flow_rate_ml_h": (1.1, 0.25, 0.0)},
    "CM7": {"battery_v": (3.82, 0.03, 0.03), "battery_soc_pct": (64.0, 8.0, 12.0), "temp_c": (33.6, 0.5, 0.5),
            "lead_impedance_kohm": (21.0, 3.0, 2.5)},
}
S5_BATTERY_GLITCH_VALUES = (-1.0, 65.535)      # the 120 out-of-range readings (battery_v < 0 or > 20)

# ------------------------------------------------------------------------------------------------- planted signals
S1 = dict(
    supplier="SUP-VOLT", cell_material="MAT-CELL-18650", cell_lot="CL-24117", received=_dt.date(2026, 1, 20),
    supplier_lot="VC-2601-0917", coa_value=44.6,          # CoA internal resistance 44.6 mOhm vs USL 45 -> PASS (edge)
    pack_material="SA-BP-3S", pack_lots=["BP-26-0031", "BP-26-0032", "BP-26-0033", "BP-26-0036"],
    pack_build_dates=[_dt.date(2026, 1, 22), _dt.date(2026, 1, 26), _dt.date(2026, 1, 29)],   # 4th: after BP-0035
    ip400_lots=[f"FL-IP400-26-{n:04d}" for n in range(141, 150)], ip400_first_start=_dt.date(2026, 2, 2),
    ip400_lot_size=(188, 206), vt3_lot="FL-VT3-26-0018", vt3_start=_dt.date(2026, 3, 4),
    failure_share=0.09, failure_window=(_dt.date(2026, 7, 20), _dt.date(2026, 12, 5)),
    failure_weekly_weights={"2026-07": 0.4, "2026-08": 1.0, "2026-09": 2.0, "2026-10": 3.0, "2026-11": 2.1,
                            "2026-12": 1.0},
    sag_days=(21, 42), sag_v_drop=1.55, runtime_drop=0.72, battery_threshold_v=10.8,
    mild_sag_share=0.35, mild_sag_v_drop=0.30,
    involvement={"NONE": 0.50, "NO_INJURY": 0.38, "INJURY": 0.12},
    capa="CAPA-2026-031", capa_opened=_dt.date(2026, 10, 2),
    recall="RCL-2026-007", recall_initiated=_dt.date(2026, 11, 12),
    recall_title="IP-400 battery pack replacement - Voltacell cell lot CL-24117",
)
S2 = dict(
    product="PP20", plant="PLT-IE1", line="IE1-L2", step="SEAL", parameter="seal_temp_c", target=182.0, lsl=176.0,
    usl=188.0, sample_sd=0.85, samples_per_day=5, drift_start=_dt.date(2026, 8, 18), drift_per_day=0.15,
    drift_plateau=_dt.date(2026, 9, 25), corrected=_dt.date(2026, 10, 29),
    ncr_defect="SEAL-LEAK", failure_mode="LEAK-SEAL", capa="CAPA-2026-034", capa_opened=_dt.date(2026, 10, 28),
    # LEAK-SEAL complaints from drift-lot units, by ISO week start (Monday). Weeks before 2026-10-12 stay <= 2 in
    # total (incl. baseline) so the complaint signal first fires between 2026-10-12 and 2026-10-26.
    leak_weekly={"2026-09-14": 1, "2026-09-21": 1, "2026-09-28": 1, "2026-10-05": 2, "2026-10-12": 5,
                 "2026-10-19": 8, "2026-10-26": 10, "2026-11-02": 11, "2026-11-09": 10, "2026-11-16": 8,
                 "2026-11-23": 6, "2026-11-30": 4},
    max_weekly_before_signal=2, signal_window=(_dt.date(2026, 10, 12), _dt.date(2026, 10, 26)),
    spc_violation_window=(_dt.date(2026, 8, 25), _dt.date(2026, 9, 5)),
)
S3 = dict(
    product="CM7", firmware="3.8.0", rollout_start=_dt.date(2026, 9, 15), fleet_share=0.70,
    complaint_rate_per_device_week=0.02, failure_mode="FW-FALSE-ALARM", fix_firmware="3.8.1",
    fsn="FSN-2026-011", fsn_date=_dt.date(2026, 11, 20), capa="CAPA-2026-036", capa_opened=_dt.date(2026, 11, 3),
    fsn_title="CM-7 firmware 3.8.0 false lead-off alarms - update to 3.8.1",
)
S4 = dict(
    supplier="SUP-ALTI", bar_material="MAT-TI64-BAR", bar_lot="TI-5531", received=_dt.date(2026, 3, 9),
    supplier_lot="AT-26-0309-B", coa_value=0.14, coa_usl=0.13, deviation="DEV-2026-019",
    tray_lots=["MT-26-0210", "MT-26-0211", "MT-26-0212", "MT-26-0213"], tk9_lots=6, tk9_first_start=_dt.date(2026, 4, 6),
    tk9_lot_size=(48, 52), countries=["US", "DE", "GB", "JP"], min_hospitals=25, implant_share=0.74,
)
S6 = dict(contact_id="003DEMOERASE0001", first_name="Erika", last_name="Mustermann", country="DE",
          email="erika.mustermann@klinik-beispiel.example", phone="+49 30 5550 1234",
          title="Biomedical Engineering Manager")
S7 = dict(customer="C100245", name="Celtic MedSupply Distribution", type="DIST", country_from="IE",
          city_from="Dublin", country_to="NL", city_to="Rotterdam", moved=_dt.date(2026, 6, 15),
          multi_version_customers=260, deleted_customers=6)
S5 = dict(sap_duplicate_serial_rows=12, mes_invalid_gtin=25, telemetry_unregistered=300, telemetry_future=60,
          telemetry_battery_range=120, sf_orphan_assets=15, complaints_lot_only=40, complaints_event_after_received=10,
          future_event_time="2036-02-07T06:28:16Z")   # NTP era-rollover clock reset on a few gateways
HISTORIC_RECALL = dict(recall="RCL-2025-003", product="SS60", material="MAT-STAPLE-60", initiated=_dt.date(2025, 6, 18),
                       title="SS-60 staple cartridge formed-height drift - Brightforge lot", capa="CAPA-2025-012",
                       capa_opened=_dt.date(2025, 6, 2), capa_closed=_dt.date(2025, 10, 30))
PRECURSOR_SHARE = 0.55                      # monitored baseline failures with a telemetry precursor
PRECURSOR_DAYS = (6, 16)
CAPAS_PER_YEAR = {2025: 30, 2026: 40}
N_OTHER_CASES = 1600
NCR_RATE_PER_LOT = 0.22
INCOMING_NCR_RATE = 0.06

# ------------------------------------------------------------------------------------------------- analytics (pipeline)
SPC_BASELINE_DAYS = 90
SPC_RULE2_RUN = 9
SPC_RULE3_RUN = 6
# Process series per line: (product, step, parameter, uom, target, sd of samples, lsl, usl, samples per day)
SPC_SERIES = [
    ("PP20", "IE1-L2", "SEAL", "seal_temp_c", "C", 182.0, 0.85, 176.0, 188.0, 5),
    ("PP20", "IE1-L2", "SEAL", "seal_pressure_kpa", "kPa", 310.0, 4.0, 290.0, 330.0, 5),
    ("PP20", "IE1-L1", "SEAL", "seal_temp_c", "C", 182.0, 0.85, 176.0, 188.0, 5),
    ("PP20", "IE1-L2", "FINAL_TEST", "occlusion_threshold_kpa", "kPa", 48.0, 1.2, 42.0, 54.0, 4),
    ("CM7", "IE1-L1", "LEAD_TEST", "electrode_impedance_ohm", "Ohm", 180.0, 6.0, 120.0, 240.0, 4),
    ("IP400", "US1-L1", "CALIBRATION", "flow_accuracy_pct", "%", 0.0, 0.9, -5.0, 5.0, 5),
    ("IP400", "US1-L1", "BATTERY_TEST", "pack_ir_mohm", "mOhm", 118.0, 2.5, 100.0, 140.0, 5),
    ("VT3", "US1-L2", "FINAL_TEST", "peak_pressure_kpa", "kPa", 6.0, 0.06, 5.7, 6.3, 3),
    ("TK9", "PR1-L1", "MACHINING", "tray_thickness_mm", "mm", 4.00, 0.012, 3.95, 4.05, 5),
    ("TK9", "PR1-L1", "PASSIVATION", "surface_ra_um", "um", 0.40, 0.025, 0.20, 0.60, 3),
    ("SS60", "PR1-L2", "ASSEMBLY", "firing_force_n", "N", 92.0, 2.0, 80.0, 105.0, 4),
]
SIGNAL_BASELINE_WEEKS = (30, 5)   # trailing baseline window [week - 30, week - 5] (weeks)
SIGNAL_MIN_EXPECTED = 0.25
SIGNAL_Z = 3.0
SIGNAL_MIN_OBSERVED = 3
CUSUM_K = 0.5
SIGNAL_CUSUM_H = 4.0
CUSUM_WINDOW_WEEKS = 8
CONCENTRATION_WINDOW_WEEKS = 8
LOT_TOP_N = 3
LOT_CONCENTRATION_PSEUDO_COUNT = 15   # shrinks the top-lot share toward 0 when a window has few complaints
LOT_CONCENTRATION_MIN = 0.25      # >= -> LOT_RELATED
FIRMWARE_CONCENTRATION_MIN = 0.80  # with lot_concentration below LOT_CONCENTRATION_MIN -> FIRMWARE_RELATED
# Daily device health status from gold_device_health_daily (battery thresholds per product)
HEALTH = dict(
    battery_alert_v={"IP400": 10.8, "VT3": 10.8, "PP20": 3.30, "CM7": 3.30},
    battery_watch_v={"IP400": 11.3, "VT3": 11.3, "PP20": 3.45, "CM7": 3.45},
    temp_alert_c=42.0, bat_alarm_alert=2, lead_off_alert=4, occlusion_alert=3, alarm_watch=2,
)
FEATURE_WINDOWS_DAYS = (7, 28)
FEATURE_WEEK_END_DOW = 7          # Sunday (ISO)
LABEL_HORIZON_DAYS = 30
# Structured Streaming alert rules (telemetry_alerts_stream, DATA-ADV): rule -> definition
ALERT_RULES = {
    "BATTERY_SAG": dict(metric="battery_v_min", products={"IP400": 10.8, "VT3": 10.8, "PP20": 3.30, "CM7": 3.30},
                        op="<", window="1 day", min_events=1, severity="HIGH"),
    "BATTERY_ALARM_BURST": dict(alarm_family="BATTERY", op=">=", threshold=2, window="1 day", severity="HIGH"),
    "LEAD_OFF_BURST": dict(alarm_code="E-LEAD-OFF", op=">=", threshold=3, window="1 day", severity="MEDIUM"),
    "OVER_TEMP": dict(metric="temp_c_max", op=">", threshold=42.0, window="1 day", min_events=1, severity="HIGH"),
    "OCCLUSION_BURST": dict(alarm_family="OCCLUSION", op=">=", threshold=3, window="1 day", severity="MEDIUM"),
}
ALERT_WATERMARK = "12 hours"

# ------------------------------------------------------------------------------------------------- PII / tokens
TOKEN_SECRET_KEY = "pii-token-key"
MRN_FORMAT = "MRN{:08d}"

# ------------------------------------------------------------------------------------------------- truth manifest
TRUTH_MANIFEST = [
    ("S1", "Battery cell lot -> recall with a scope gap",
     "Cell lot CL-24117 (SUP-VOLT, CoA PASS at the edge) reaches 4 pack lots and 9 IP400 + 1 VT3 finished lots "
     "(~1,800 units); ~9 % fail with battery sag; RCL-2026-007 QMS scope = 9 IP400 lots; genealogy adds "
     "FL-VT3-26-0018 -> exactly 1 MISSED_BY_QMS lot.",
     "CL-24117,SUP-VOLT,BP-26-0031,BP-26-0032,BP-26-0033,BP-26-0036,FL-VT3-26-0018,CAPA-2026-031,RCL-2026-007"),
    ("S2", "Proactive SPC - seal temperature drift",
     "PP20 IE1-L2 SEAL seal_temp_c drifts +0.15 C/day from 2026-08-18: first Western Electric violation "
     "2026-08-25..2026-09-05; LEAK-SEAL complaint signal first_signal_week 2026-10-12..2026-10-26 (lead >= 5 weeks).",
     "PP20,IE1-L2,SEAL,seal_temp_c,SEAL-LEAK,LEAK-SEAL,CAPA-2026-034"),
    ("S3", "Firmware, not lots",
     "CM7 firmware 3.8.0 (OTA from 2026-09-15) multiplies E-LEAD-OFF x6; FW-FALSE-ALARM signal classified "
     "FIRMWARE_RELATED with top_firmware 3.8.0 and lot_concentration < 0.25; FSN-2026-011 scoped by firmware.",
     "CM7,3.8.0,3.8.1,FW-FALSE-ALARM,FSN-2026-011,CAPA-2026-036"),
    ("S4", "Implant what-if (HIPAA)",
     "Ti bar lot TI-5531 (SUP-ALTI, oxygen 0.14 % > 0.13 %, CONCESSION DEV-2026-019) -> trays MT-26-0210..0213 "
     "-> 6 TK9 lots ~300 units, ~220 implanted in >= 25 hospitals in US, DE, GB, JP; patients only as tokens.",
     "TI-5531,SUP-ALTI,DEV-2026-019,MT-26-0210,MT-26-0211,MT-26-0212,MT-26-0213"),
    ("S5", "Data-quality traps (exact counts)",
     "12 duplicate SAP serial rows; 25 invalid GTIN check digits; telemetry 300 unregistered / 60 future / "
     "120 battery out of range; ~1 % duplicate messages; 15 orphan assets; dirty BillingCountry; 40 lot-only "
     "complaints; 10 event_date > received_date; cell_imbalance_mv from firmware 4.3.0 (2026-10-01).",
     "bronze_sap_serials,bronze_mes_serial_assignment,bronze_iot_telemetry,bronze_sf_asset,bronze_qms_complaint"),
    ("S6", "GDPR erasure", "Contact 003DEMOERASE0001 (DE) is the demo erasure subject.", "003DEMOERASE0001"),
    ("S7", "SCD2 customer move",
     "C100245 moves IE -> NL on 2026-06-15 (2 versions); >= 250 customers have > 1 version; shipments join "
     "point-in-time.", "C100245"),
]

# ------------------------------------------------------------------------------------------------- text / formats
DIAL_CODES = {"US": "1", "CA": "1", "MX": "52", "BR": "55", "GB": "44", "IE": "353", "DE": "49", "FR": "33",
              "IT": "39", "ES": "34", "NL": "31", "SE": "46", "CH": "41", "JP": "81", "AU": "61", "IN": "91",
              "SG": "65", "KR": "82"}
STREET_NAMES = ["Harbour Road", "Station Street", "Mill Lane", "Park Avenue", "Church Road", "Bridge Street",
                "Elm Grove", "Market Square", "Riverside Drive", "College Road", "Kings Way", "Lake View"]
NCR_DEFECTS = {
    "IP400": ["SOLDER-BRIDGE", "FLOW-CAL-OOT", "HOUSING-CRACK", "LABEL-ERROR", "DOOR-LATCH"],
    "VT3": ["SOLDER-BRIDGE", "BLOWER-NOISE", "LEAK-TEST-FAIL", "LABEL-ERROR"],
    "PP20": ["CANNULA-DEFECT", "LABEL-ERROR", "PARTICULATE", "ADHESIVE-VOID", "SEAL-LEAK"],
    "CM7": ["ELECTRODE-GEL", "SOLDER-BRIDGE", "LABEL-ERROR", "HOUSING-SCRATCH"],
    "TK9": ["DIM-OOT", "SURFACE-FINISH", "PASSIVATION", "PKG-SEAL"],
    "SS60": ["FIRING-FORCE", "STAPLE-FORM", "LABEL-ERROR", "HOUSING-CRACK"],
    "HALB": ["SOLDER-BRIDGE", "AOI-DEFECT", "CELL-MISMATCH", "DIM-OOT"],
    "ROH": ["DIM-OOT", "COA-MISMATCH", "COSMETIC", "CONTAMINATION", "PACKAGING"],
}
NCR_DISPOSITIONS = {"REWORK": 0.35, "SCRAP": 0.30, "USE_AS_IS": 0.20, "RETURN_TO_SUPPLIER": 0.15}
PROCEDURES = {"Primary TKA": 0.9, "Revision TKA": 0.1}
CASE_TYPES = {"Question": 0.45, "Service": 0.30, "Training": 0.15, "Return": 0.10}
CASE_ORIGINS = {"Phone": 0.45, "Email": 0.25, "Web": 0.2, "Field Rep": 0.1}
ROOT_CAUSES = ["COMPONENT", "PROCESS", "DESIGN", "USE_ERROR", "UNDETERMINED"]
CAPA_SOURCES = {"COMPLAINT": 0.35, "NCR": 0.35, "AUDIT": 0.15, "SUPPLIER": 0.15}
PRECURSOR_BY_MODE = {"BATT-SHUTDOWN": "BATTERY", "OCCL-FAIL": "OCCLUSION", "MOTOR-FAIL": "MOTOR",
                     "BLOWER-FAIL": "MOTOR", "DISPLAY-FAIL": "THERMAL", "ALARM-FAIL": "THERMAL",
                     "PRES-SENSOR": "THERMAL", "LEAK-SEAL": "PRESSURE_DROP"}
S1_PENDING_FAILURES = 25                    # monitored S1 units that will fail after as_of (sag already visible)
S1_PENDING_WINDOW = (_dt.date(2026, 12, 12), _dt.date(2027, 1, 25))
HISTORIC_RECALL_COMPLAINTS = 14
LOT_ONLY_FAMILIES = ("PP20", "CM7", "SS60", "TK9")
UNLINKED_COMPLAINTS = 8
