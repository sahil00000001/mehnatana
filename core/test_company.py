"""Keshav Bhaiya Pvt Ltd (KBPL): a made-up business for testing PayCore on the live site.

28 staff with every detail filled in. All numbers (PAN, Aadhaar, UAN, ESIC, bank) are made up but in the right
format; emails are @example.com, so nothing reaches a real person. Marked by its labour number TEST-LIN-KBPL, so a
real company with the same code is never touched. Created, reset or deleted with `manage.py seed_test_company`.
"""
import random
from datetime import date
from decimal import Decimal as D

from django.db import transaction

from companies.models import Company
from employees.models import Department, Designation, Employee, SalaryRevision
from employees.rules import default_eps_member, first_revision_month
from payroll import engine

CODE = "KBPL"
MARK = "TEST-LIN-KBPL"
START = date(2026, 10, 1)

COMPANY = dict(
    code=CODE, legal_name="Keshav Bhaiya Pvt Ltd", trade_name="Keshav Bhaiya Pvt Ltd",
    address_line1="Plot 14, Okhla Industrial Area Phase II", address_line2="Near Crown Plaza",
    city="New Delhi", state="DL", pincode="110020", phone="011 4105 2233", email="accounts@keshavbhaiya.example.com",
    pan="AAKCK4821M", tan="DELK04821B", gstin="07AAKCK4821M1Z3", pf_establishment_code="DLCPM0048213000",
    esic_employer_code="10001234560001001", lin=MARK, signatory_name="Keshav Sharma",
    signatory_designation="Director", payroll_start_month=START, weekly_off_days="6", salary_divisor="CALENDAR",
    amount_paid_mode="GROSS", pf_enabled=True, pf_employee_rate=D("12.00"), pf_restrict_to_ceiling=True,
    esi_enabled=True, pt_enabled=False, pt_state="DL", tds_enabled=True, notice_period_days=30, probation_months=3,
)

DUTIES = {
    "General Manager": "Runs the business day to day and leads all departments.",
    "Accounts Manager": "Keeps the books, pays vendors and files GST, PF and ESI returns.",
    "Operations Supervisor": "Plans daily dispatch and supervises warehouse and delivery staff.",
    "Sales Manager": "Leads the sales team and looks after key customers.",
    "Warehouse In-charge": "Receives, stores and issues stock and keeps the stock register.",
    "Helper": "Loads, unloads and arranges goods in the warehouse.",
    "Housekeeping": "Keeps the office and warehouse clean.",
    "Driver": "Drives the delivery vehicle and keeps it in good condition.",
    "Accountant": "Records daily accounts, bank entries and vendor bills.",
    "HR Executive": "Handles attendance, joining papers and staff records.",
    "Security Guard": "Guards the gate and keeps the visitor register.",
    "Sales Executive": "Visits customers, takes orders and follows up payments.",
    "Loader": "Loads and unloads delivery vehicles.",
    "Billing Assistant": "Makes invoices and delivery challans.",
    "Delivery Boy": "Delivers orders on a two-wheeler and collects payments.",
    "Sales Trainee": "Learns the products and helps the sales executives.",
    "Store Keeper": "Keeps the store and issues material against slips.",
    "Maintenance Technician": "Repairs electrical and machine faults in the warehouse.",
    "Cashier": "Handles cash, deposits it in the bank and keeps the cash book.",
    "Receptionist": "Attends calls and visitors at the front desk.",
    "Dispatch Coordinator": "Plans routes and tracks every dispatch until delivery.",
    "Accounts Assistant": "Helps with bank reconciliation and vendor payments.",
    "Area Sales Officer": "Looks after dealers in one area and meets sales targets.",
}

# code, first, surname, gender, birth, joining, department, designation, reports to, skill, type, monthly salary,
# paid by, relation, relation name
STAFF = [
    ("E001", "Keshav", "Sharma", "M", date(1978, 3, 14), date(2016, 4, 1), "Management", "General Manager", None,
     "Skilled", "Permanent", 48000, "Bank", "Father", "Ram Prakash Sharma"),
    ("E002", "Sahil", "Vats", "M", date(1996, 8, 22), date(2019, 7, 1), "Accounts", "Accounts Manager", "E001",
     "Skilled", "Permanent", 38000, "Bank", "Father", "Suresh Vats"),
    ("E003", "Ekansh", "Agarwal", "M", date(1998, 1, 9), date(2021, 2, 15), "Operations", "Operations Supervisor",
     "E001", "Skilled", "Permanent", 30000, "Bank", "Father", "Manoj Agarwal"),
    ("E004", "Harsh", "Verma", "M", date(1999, 11, 30), date(2022, 6, 1), "Sales", "Sales Manager", "E001",
     "Skilled", "Permanent", 32000, "Bank", "Father", "Rakesh Verma"),
    ("E005", "Shashi", "Bhushan", "M", date(1985, 5, 17), date(2018, 9, 10), "Warehouse", "Warehouse In-charge",
     "E003", "Skilled", "Permanent", 26000, "Bank", "Father", "Kailash Bhushan"),
    ("E006", "Ramesh", "Yadav", "M", date(1982, 2, 11), date(2015, 8, 3), "Warehouse", "Helper", "E005",
     "Unskilled", "Permanent", 20500, "Bank", "Father", "Shivcharan Yadav"),
    ("E007", "Sunita", "Devi", "F", date(1987, 12, 1), date(2020, 1, 6), "HR and Admin", "Housekeeping", "E011",
     "Unskilled", "Permanent", 18500, "Cash", "Spouse", "Mahesh Kumar"),
    ("E008", "Mohd.", "Imran", "M", date(1990, 4, 25), date(2019, 3, 11), "Delivery", "Driver", "E003",
     "Semi-skilled", "Permanent", 24000, "Bank", "Father", "Mohd. Salim"),
    ("E009", "Pooja", "Rawat", "F", date(1997, 7, 19), date(2023, 5, 2), "Accounts", "Accountant", "E002",
     "Skilled", "Permanent", 27000, "Bank", "Father", "Dinesh Rawat"),
    ("E010", "Deepak", "Chauhan", "M", date(1993, 9, 8), date(2021, 10, 18), "Delivery", "Driver", "E003",
     "Semi-skilled", "Permanent", 23500, "Bank", "Father", "Satpal Chauhan"),
    ("E011", "Anjali", "Mishra", "F", date(2000, 3, 27), date(2024, 7, 15), "HR and Admin", "HR Executive", "E001",
     "Skilled", "Permanent", 25000, "Bank", "Father", "Anil Mishra"),
    ("E012", "Vikram", "Singh", "M", date(1989, 6, 2), date(2017, 11, 20), "HR and Admin", "Security Guard", "E011",
     "Unskilled", "Permanent", 19500, "Bank", "Father", "Balwant Singh"),
    ("E013", "Neha", "Bhatt", "F", date(2001, 10, 12), date(2025, 1, 8), "Sales", "Sales Executive", "E004",
     "Semi-skilled", "Permanent", 22000, "Bank", "Father", "Harish Bhatt"),
    ("E014", "Rajesh", "Paswan", "M", date(1991, 1, 21), date(2020, 9, 1), "Warehouse", "Loader", "E005",
     "Unskilled", "Permanent", 19000, "Cash", "Father", "Ramdeo Paswan"),
    ("E015", "Kavita", "Negi", "F", date(1994, 8, 30), date(2022, 3, 14), "Accounts", "Billing Assistant", "E002",
     "Semi-skilled", "Permanent", 21500, "Bank", "Spouse", "Rakesh Negi"),
    ("E016", "Arjun", "Thakur", "M", date(2002, 5, 5), date(2026, 9, 1), "Delivery", "Delivery Boy", "E003",
     "Unskilled", "Probation", 17500, "UPI", "Father", "Mohan Thakur"),
    ("E017", "Priya", "Saini", "F", date(2003, 2, 14), date(2026, 10, 5), "Sales", "Sales Trainee", "E004",
     "Semi-skilled", "Probation", 16500, "Bank", "Father", "Rajkumar Saini"),
    ("E018", "Manoj", "Kushwaha", "M", date(1984, 7, 7), date(2016, 12, 12), "Warehouse", "Store Keeper", "E005",
     "Semi-skilled", "Permanent", 23000, "Bank", "Father", "Shivnath Kushwaha"),
    ("E019", "Sanjay", "Prajapati", "M", date(1988, 11, 11), date(2019, 8, 19), "Operations",
     "Maintenance Technician", "E003", "Skilled", "Contract", 24500, "Bank", "Father", "Gopal Prajapati"),
    ("E020", "Rekha", "Joshi", "F", date(1980, 4, 4), date(2018, 2, 1), "Accounts", "Cashier", "E002",
     "Semi-skilled", "Permanent", 23000, "Bank", "Spouse", "Prakash Joshi"),
    ("E021", "Amit", "Chaudhary", "M", date(1995, 12, 24), date(2023, 11, 6), "Sales", "Sales Executive", "E004",
     "Semi-skilled", "Fixed-term", 22500, "Bank", "Father", "Jaipal Chaudhary"),
    ("E022", "Geeta", "Bisht", "F", date(1992, 9, 16), date(2024, 2, 19), "HR and Admin", "Receptionist", "E011",
     "Semi-skilled", "Part-time", 15000, "Bank", "Spouse", "Naveen Bisht"),
    ("E023", "Rohit", "Malhotra", "M", date(1990, 2, 28), date(2025, 6, 2), "Operations", "Dispatch Coordinator",
     "E003", "Skilled", "Fixed-term", 28000, "Bank", "Father", "Sunil Malhotra"),
    ("E024", "Farhan", "Qureshi", "M", date(1998, 6, 10), date(2022, 8, 22), "Delivery", "Driver", "E003",
     "Semi-skilled", "Permanent", 23500, "Bank", "Father", "Akram Qureshi"),
    ("E025", "Meena", "Kumari", "F", date(1986, 3, 3), date(2017, 5, 15), "HR and Admin", "Housekeeping", "E011",
     "Unskilled", "Permanent", 18000, "Cash", "Spouse", "Ravi Kumar"),
    ("E026", "Suresh", "Pal", "M", date(1975, 10, 20), date(2015, 4, 6), "Warehouse", "Helper", "E005",
     "Unskilled", "Permanent", 20000, "Bank", "Father", "Hari Pal"),
    ("E027", "Nisha", "Rana", "F", date(1999, 1, 25), date(2021, 7, 12), "Accounts", "Accounts Assistant", "E002",
     "Semi-skilled", "Permanent", 21000, "Bank", "Father", "Jagdish Rana"),
    ("E028", "Gaurav", "Kapoor", "M", date(1994, 4, 18), date(2020, 4, 20), "Sales", "Area Sales Officer", "E004",
     "Skilled", "Permanent", 30000, "Bank", "Father", "Vinod Kapoor"),
]

ADDRESSES = [
    "H.No. 23, Gali No. 4, Sangam Vihar, New Delhi 110080",
    "B-112, Sector 7, Rohini, Delhi 110085",
    "45/3, Kalkaji Extension, New Delhi 110019",
    "RZ-77, Uttam Nagar West, New Delhi 110059",
    "C-9, Lajpat Nagar II, New Delhi 110024",
    "212, Pocket 5, Mayur Vihar Phase 1, Delhi 110091",
    "D-34, Govindpuri, New Delhi 110019",
    "17, Shastri Nagar, Delhi 110052",
    "F-56, Laxmi Nagar, Delhi 110092",
    "Flat 3B, Tughlakabad Extension, New Delhi 110019",
]
BANKS = [("State Bank of India", "SBIN"), ("HDFC Bank", "HDFC"), ("Punjab National Bank", "PUNB"),
         ("ICICI Bank", "ICIC"), ("Bank of Baroda", "BARB")]


def test_company():
    return Company.objects.filter(code=CODE, lin=MARK).first()


def _numbers(rng, used, make):
    while True:
        value = make()
        if value not in used:
            used.add(value)
            return value


@transaction.atomic
def create_test_company():
    """Create the company and its 28 staff. Returns the company."""
    rng = random.Random(2611)  # the same made-up numbers every time
    company = Company(**COMPANY)
    company.full_clean()
    company.save()
    used = set()
    digits = "0123456789"
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    depts, desigs, people = {}, {}, {}
    for i, (code, first, surname, gender, dob, doj, dept, desig, _boss, skill, kind, salary, paid_by, rel,
            rel_name) in enumerate(STAFF):
        if dept not in depts:
            depts[dept] = Department.objects.create(company=company, name=dept)
        if desig not in desigs:
            desigs[desig] = Designation.objects.create(company=company, name=desig)
        bank_name, bank_code = BANKS[i % len(BANKS)]
        covered = skill == "Unskilled" or salary <= 21000  # ESI wages within ₹21,000 with the minimum-wage split
        structure = engine.Structure(basic=D(salary))
        name_part = "".join(ch for ch in f"{first}.{surname}".lower() if ch.isalpha() or ch == ".").strip(".")
        emp = Employee(
            company=company, emp_code=code, first_name=first, surname=surname, gender=gender, date_of_birth=dob,
            relation_type=rel, relation_name=rel_name, date_of_joining=doj, designation=desigs[desig],
            department=depts[dept], employment_type=kind, skill_category=skill, nature_of_duties=DUTIES[desig],
            mobile=_numbers(rng, used, lambda: rng.choice("6789") + "".join(rng.choice(digits) for _ in range(9))),
            email=f"{name_part.replace('..', '.')}@example.com", address=ADDRESSES[i % len(ADDRESSES)],
            pan=_numbers(rng, used, lambda: "".join(rng.choice(letters) for _ in range(3)) + "P" + surname[0].upper()
                         + "".join(rng.choice(digits) for _ in range(4)) + rng.choice(letters)),
            aadhaar=_numbers(rng, used, lambda: rng.choice("23456789") + "".join(rng.choice(digits) for _ in range(11))),
            aadhaar_consent=True,
            uan=_numbers(rng, used, lambda: "1013" + "".join(rng.choice(digits) for _ in range(8))),
            name_as_per_uan="", esic_ip_no=_numbers(rng, used, lambda: "2026" + "".join(
                rng.choice(digits) for _ in range(6))) if covered else "",
            payment_mode=paid_by, pf_member=True,
            eps_member=default_eps_member(dob, doj, structure), esi_override="AUTO",
            tax_regime="OLD" if code == "E001" else "NEW",
            old_regime_deductions_annual=D(150000) if code == "E001" else D(0),
        )
        if paid_by == "Bank":
            emp.bank_name = bank_name
            emp.ifsc = _numbers(rng, used, lambda: bank_code + "0" + "".join(rng.choice(digits) for _ in range(6)))
            emp.bank_account_no = _numbers(rng, used, lambda: "".join(rng.choice(digits) for _ in range(
                rng.choice((11, 12, 14, 16)))))
        emp.full_clean(exclude=["reports_to"])
        emp.save()
        SalaryRevision.objects.create(
            company=company, employee=emp, effective_from=first_revision_month(company, doj), basic=D(salary),
            source=SalaryRevision.Source.OPENING, reason="Starting salary (test company)")
        people[code] = emp
    for row in STAFF:
        if row[8]:
            people[row[0]].reports_to = people[row[8]]
            people[row[0]].save(update_fields=["reports_to"])
    return company
