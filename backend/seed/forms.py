"""Starting forms. HR changes them on screen or adds others. The questions follow the official form named in `basis`."""


def q(key, label, type="text", required=True, fill="", options=()):
    d = {"key": key, "label": label, "type": type, "required": required}
    return d | ({"fill": fill} if fill else {}) | ({"options": list(options)} if options else {})


def note(key, label):
    return {"key": key, "label": label, "type": "note", "required": False}


def nominees(n):
    out = []
    for i in range(1, n + 1):
        first = i == 1
        out += [note(f"n{i}", f"Nominee {i}" + ("" if first else " (leave empty if there is none)")), q(f"n{i}_name", "Name in full and full address", "longtext", first), q(f"n{i}_relation", "Relationship with you", "text", first), q(f"n{i}_age", "Age", "number", first), q(f"n{i}_share", "Share of the gratuity in %", "number", first)]
    return out


FORMS = [
    dict(name="Nomination for gratuity (Form III)", at_joining=True, signature=True, basis="Social Security (Central) Rules, 2026, rule 32, Form-III. Due within 90 days after one year of service; it may be given earlier.",
         description="Says who receives your gratuity if you die. Print it twice after sending: the employer returns one attested copy to you. Write each nominee's Aadhaar number on the print by hand; this system does not keep it.",
         fields=[q("name", "Name in full", fill="employee_name"), q("parent", "Father's or spouse's name", fill="parent_name"), q("born", "Date of birth", "date", fill="birth_date"), q("sex", "Sex", fill="gender"), q("religion", "Religion", required=False), q("marital", "Unmarried, married, widow or widower", "choice", options=["Unmarried", "Married", "Widow", "Widower"]),
                 q("department", "Department, branch or section", fill="department"), q("post", "Post held, with ticket or serial number", fill="designation"), q("code", "Staff code", fill="employee_code"), q("appointed", "Date of appointment", "date", fill="joined_on"), q("retires", "Date of superannuation", "date", False), q("address", "Permanent address: village, post office, thana, sub-division, district, State, PIN code", "longtext", fill="address"), q("mail", "Email", fill="email", required=False), q("phone", "Mobile", fill="phone"),
                 *nominees(3), note("decl", "Declarations"), q("family", "The persons named are members of my family as the Code defines it", "bool", False), q("nofamily", "I have no family, and this nomination lapses if I get one", "bool", False), q("parents", "My father, mother or parents are", "choice", options=["Dependent on me", "Not dependent on me"]),
                 q("excluded", "I have excluded my husband from my family by a notice to the competent authority", "bool", False), q("excluded_on", "Date of that notice", "date", False), q("earlier", "This replaces an earlier nomination", "bool", False), q("witness", "If you sign with a thumb impression: names and addresses of two witnesses", "longtext", False)]),
    dict(name="Family details for ESI and provident fund", at_joining=True, signature=True, basis="Social Security (Central) Rules, 2026, rule 18: ESI registration on or before the day of joining, family details within 30 days. New provident fund members give family details on the EPFO portal.",
         description="HR enters these details on the ESIC and EPFO websites. Only the last four digits of an Aadhaar number are kept here.",
         fields=[q("before", "Were you a member of the provident fund before?", "choice", options=["Yes", "No"]), q("last_employer", "Last employer", required=False), q("left_on", "Date you left there", "date", False), q("scheme", "Do you get a pension certificate or withdrew the pension fund?", "choice", False, options=["Neither", "Scheme certificate", "Withdrawn"]),
                 q("family", "Family members: name, relation, date of birth, and whether they live with you (one per line)", "longtext"), q("dispensary", "Dispensary or clinic you prefer near your home", required=False), q("photo", "Family photograph", "file", False)]),
    dict(name="Consent to use Aadhaar and personal data", at_joining=True, signature=True, basis="Digital Personal Data Protection Act, 2023: consent for personal data. The appointment letter shows Aadhaar only after consent.",
         description="You can withdraw this consent at any time by writing to HR.",
         fields=[note("text", "The company uses the details you gave to employ and pay you, and passes them to the provident fund, ESI and tax authorities as the law requires."), q("aadhaar", "I agree that my Aadhaar number is given to the provident fund and ESI authorities, and that its last four digits are kept here", "choice", options=["I agree", "I do not agree"])]),
]
