"""Starting statutory values. Every one is unverified: the source is a secondary publication, because no official site could be
reached when this was written. A payroll professional must check each value and fill in “verified by” before live use."""
from datetime import date

NOTE = "Not yet checked against the official text."
SEEN = "The official page was read on 23 December 2026 and agrees. A payroll professional still has to verify it."
ITAX = "https://www.incometax.gov.in/iec/foportal/help/individual/return-applicable-1"
TG = "https://taxguru.in/"
PF = "S.O. 5109(E), as reported by taxguru.in and corplawupdates.in"
SLABS_NEW = [[400000, 0], [800000, 5], [1200000, 10], [1600000, 15], [2000000, 20], [2400000, 25], [None, 30]]
OLD = [[250000, 0], [500000, 5], [1000000, 20], [None, 30]]

RULES = [
    # key, jurisdiction, start, end, value, source, url, note
    ("pf.ceiling", "", date(2014, 9, 1), date(2026, 9, 16), {"amount": 15000}, "Provident fund wage ceiling before 17 September 2026", TG, NOTE),
    ("pf.ceiling", "", date(2026, 9, 17), None, {"amount": 25000}, PF, TG, NOTE + " September 2026 is split by days: 16 at the old ceiling and 14 at the new one."),
    ("pf.rates", "", date(2014, 9, 1), None, {"employee": 12, "employer": 12, "eps": "8.33", "edli": "0.5", "admin": "0.5", "eps_max_age": 58}, "EPF, EPS and EDLI schemes, as reported by taxguru.in", TG, NOTE + " The minimum monthly administration charge for an establishment is not applied."),
    ("esi", "", date(2019, 7, 1), None, {"ceiling": 21000, "ceiling_disability": 25000, "employee": "0.75", "employer": "3.25", "exempt_daily_wage": 176}, "ESI rates and S.O. 6338(E) and 6339(E), as reported by scconline.com and taxaj.com", "https://www.scconline.com/", NOTE),
    ("wages.exclusion_limit", "", date(2025, 11, 21), None, {"percent": 50, "applies_to": ["pf", "esi", "gratuity"]}, "Definition of wages in the labour codes, in force from 21 November 2025", TG, NOTE + " Remove a law from the list to turn the 50% test off for it."),
    ("deductions.limit", "", date(2000, 1, 1), None, {"percent": 50}, "Limit on deductions from wages under the wages law", TG, NOTE + " The limit is higher where a cooperative society is paid."),
    ("overtime.hourly", "", date(2000, 1, 1), None, {"days": 26, "hours": 8}, "Usual divisor for hourly wages", TG, NOTE),
    ("gratuity", "", date(2018, 3, 29), None, {"days": 15, "divisor": 26, "ceiling": 2000000, "min_years": 5, "fixed_term_min_years": 1}, "Gratuity law; fixed-term rule under the Social Security Code", TG, NOTE + " Before 21 November 2025 fixed-term staff also needed five years."),
    ("bonus", "", date(2025, 11, 21), None, {"eligibility": 21000, "calculation_ceiling": 7000, "min_percent": "8.33", "min_days": 30}, "S.O. 4711(E), as reported by taxguru.in", TG, NOTE + " Uses the state minimum wage instead of 7,000 where that is higher; enter it here if so."),
    ("settlement.due", "", date(2025, 11, 21), None, {"working_days": 2}, "Code on Wages: settlement within two working days of leaving", TG, NOTE),
    ("due.days", "", date(2000, 1, 1), None, {"pf": 15, "esi": 15, "tds": 7, "pt": 20, "lwf": 15}, "Usual due days in the following month", TG, NOTE + " Professional tax and welfare fund dates differ by state."),
    ("forms", "", date(2000, 1, 1), date(2026, 3, 31), {"certificate": "Form 16", "quarterly": "Form 24Q", "declaration": "Form 12BB"}, "Income-tax Rules, 1962", TG, NOTE),
    ("forms", "", date(2026, 4, 1), None, {"certificate": "Form 130", "quarterly": "Form 138", "declaration": "Form 124"}, "Income-tax Rules, 2026, as reported by taxguru.in and taxclue.in", TG, NOTE),
    ("tax.new", "", date(2025, 4, 1), None, {"standard_deduction": 75000, "slabs": SLABS_NEW, "rebate_income": 1200000, "rebate_max": 60000, "marginal_relief": True, "surcharge": [[5000000, 0], [10000000, 10], [20000000, 15], [None, 25]], "cess": 4, "no_pan_percent": 20, "allows_deductions": False},
     "Income Tax Department portal (slabs, rebate, surcharge, cess) and Memorandum to the Finance Bill 2026, Part I-B, for tax year 2026-27", ITAX,
     SEEN + " The standard deduction of 75,000 and the rate without a PAN were not on those pages."),
    ("tax.old", "", date(2025, 4, 1), None, {"standard_deduction": 50000, "slabs": OLD, "slabs_60": [[300000, 0], *OLD[1:]], "slabs_80": [[500000, 0], *OLD[2:]], "rebate_income": 500000, "rebate_max": 12500, "marginal_relief": False, "surcharge": [[5000000, 0], [10000000, 10], [20000000, 15], [50000000, 25], [None, 37]], "cess": 4, "no_pan_percent": 20,
                                             "allows_deductions": True, "limits": {"80c": 150000, "80d": 25000, "home_loan": 200000}}, "Income Tax Department portal (slabs by age, rebate, surcharge, cess)", ITAX, SEEN + " The deduction limits and the standard deduction were not on that page. The higher health insurance limit for senior citizens is not applied automatically."),
    ("pt", "TN/Chennai", date(2024, 4, 1), None, {"basis": "half_yearly", "slabs": [[21000, 0], [30000, 180], [45000, 425], [60000, 930], [75000, 1025], [None, 1250]], "collect_months": [9, 3]}, "Greater Chennai Corporation half-yearly slabs, from secondary sources", "https://chennaicorporation.gov.in/", NOTE + " Sources disagree on the start date (April or October 2024), and the 60,001 to 75,000 slab needs a check."),
    ("pt", "MH", date(2023, 4, 1), None, {"basis": "monthly", "slabs": [[7500, 0], [10000, 175], [None, 200]], "february": 300, "female_exempt_upto": 25000}, "Maharashtra professional tax, from secondary sources", TG, NOTE),
    ("pt", "KA", date(2025, 4, 1), None, {"basis": "monthly", "slabs": [[24999, 0], [None, 200]], "february": 300}, "Karnataka professional tax, from secondary sources", TG, NOTE + " Sources disagree on the threshold (15,000 or 25,000)."),
    ("lwf", "TN", date(2020, 1, 1), None, {"employee": 20, "employer": 40, "months": [12]}, "Tamil Nadu Labour Welfare Fund, from secondary sources", TG, NOTE),
    ("lwf", "KA", date(2020, 1, 1), None, {"employee": 50, "employer": 100, "months": [12]}, "Karnataka Labour Welfare Fund, from secondary sources", TG, NOTE),
    ("lwf", "MH", date(2024, 3, 18), None, {"employee": 25, "employer": 75, "months": [6, 12]}, "Maharashtra Labour Welfare Fund, from secondary sources", TG, NOTE),
]

# code, name, kind, then: prorate, taxable, pf, esi, gratuity, bonus, exclusion, variable, order
E, X, R = "earning", "deduction", "employer"
COMPONENTS = [
    ("BASIC", "Basic pay", E, 1, 1, 1, 1, 1, 1, 0, 0, 10), ("DA", "Dearness allowance", E, 1, 1, 1, 1, 1, 1, 0, 0, 11), ("HRA", "House rent allowance", E, 1, 1, 0, 1, 0, 0, 1, 0, 12), ("CONV", "Conveyance allowance", E, 1, 1, 0, 0, 0, 0, 1, 0, 13),
    ("SPECIAL", "Special allowance", E, 1, 1, 1, 1, 1, 0, 0, 0, 14), ("SITE", "Site allowance", E, 1, 1, 1, 1, 0, 0, 0, 0, 15), ("PHONE", "Phone allowance", E, 0, 1, 0, 0, 0, 0, 0, 0, 16),
    ("SHIFT", "Shift allowance", E, 0, 1, 0, 1, 0, 0, 0, 1, 20), ("OT", "Overtime", E, 0, 1, 0, 1, 0, 0, 1, 1, 21), ("LEAVE_ENC", "Leave encashment", E, 0, 1, 0, 0, 0, 0, 0, 1, 22), ("INCENTIVE", "Incentive", E, 0, 1, 0, 1, 0, 0, 0, 1, 23),
    ("BONUS", "Statutory bonus", E, 0, 1, 0, 0, 0, 0, 1, 1, 24), ("ARREAR", "Arrears of wages", E, 0, 1, 1, 1, 0, 0, 0, 1, 25), ("ARREAR_OTH", "Arrears of allowances", E, 0, 1, 0, 1, 0, 0, 0, 1, 26), ("REIMB", "Reimbursement", E, 0, 0, 0, 0, 0, 0, 0, 1, 27), ("REIMB_TAX", "Taxable reimbursement", E, 0, 1, 0, 0, 0, 0, 0, 1, 28),
    ("PF", "Provident fund", X, 0, 0, 0, 0, 0, 0, 0, 0, 40), ("ESI", "ESI", X, 0, 0, 0, 0, 0, 0, 0, 0, 41), ("PT", "Professional tax", X, 0, 0, 0, 0, 0, 0, 0, 0, 42), ("LWF", "Labour welfare fund", X, 0, 0, 0, 0, 0, 0, 0, 0, 43), ("TDS", "Income tax", X, 0, 0, 0, 0, 0, 0, 0, 0, 44),
    ("ARREAR_REC", "Recovery of overpaid wages", X, 0, 0, 0, 0, 0, 0, 0, 1, 45), ("TRAVEL_REC", "Travel advance recovery", X, 0, 0, 0, 0, 0, 0, 0, 1, 46), ("BENEFIT", "Benefit contribution", X, 0, 0, 0, 0, 0, 0, 0, 0, 47), ("LOAN", "Loan recovery", X, 0, 0, 0, 0, 0, 0, 0, 0, 48), ("OTHER_DED", "Other deduction", X, 0, 0, 0, 0, 0, 0, 0, 1, 49),
    ("PF_ER", "Employer provident fund", R, 0, 0, 0, 0, 0, 0, 0, 0, 60), ("EPS_ER", "Employer pension", R, 0, 0, 0, 0, 0, 0, 0, 0, 61), ("EDLI_ER", "Employer deposit-linked insurance", R, 0, 0, 0, 0, 0, 0, 0, 0, 62), ("PF_ADMIN", "Provident fund administration", R, 0, 0, 0, 0, 0, 0, 0, 0, 63), ("ESI_ER", "Employer ESI", R, 0, 0, 0, 0, 0, 0, 0, 0, 64), ("LWF_ER", "Employer welfare fund", R, 0, 0, 0, 0, 0, 0, 0, 0, 65),
]
