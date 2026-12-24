"""Words for the demo. Every company, person and policy here is invented."""

FEMALE = "Anitha Bhavani Chitra Deepa Divya Esther Farzana Gayathri Harini Indira Jaya Kavitha Lakshmi Latha Malathi Meena Nandini Nisha Padma Pooja Priya Radha Rekha Revathi Sandhya Sangeetha Shalini Shanthi Sneha Sudha Sumathi Swathi Uma Vani Vidya Yamuna Zainab Asha Bindu Geetha".split()
MALE = "Aravind Arjun Ashok Balaji Bharath Chandran David Dinesh Ganesh Gopal Hari Imran Jagan Joseph Karthik Kiran Kumar Lokesh Madhan Manoj Mohan Murugan Naveen Nitin Prakash Prasad Raghu Rajesh Ramesh Ravi Sanjay Saravanan Selvam Senthil Sridhar Suresh Tarun Vasanth Vijay Vinod Yusuf Anil Deepak Girish Harish Jeevan Mahesh Pradeep Rahul Santosh".split()
LAST = "Aiyappan Bose Chaudhary Dorai Elango Fernandes Ghosh Gowda Hegde Iyer Jadhav Kale Krishnan Kulkarni Lobo Mani Menon Mishra Naidu Nair Natarajan Pandian Patil Pillai Rajan Ramasamy Rao Reddy Sahoo Samuel Sekar Sharma Shetty Subramani Sundaram Thomas Varghese Velan Venkat Yadav".split()

POLICIES = [
    ("LEAVE", "Leave policy", "Leave", """# Who this covers
Every employee on the company's rolls. Contract workers follow their contractor's rules.

# Casual leave
You get 12 days of casual leave a year, credited one day a month. You can take half a day. Unused casual leave lapses on 31 December.

# Sick leave
You get 8 days of sick leave a year. For more than three days in a row, attach a medical certificate.

# Earned leave
You get 15 days of earned leave a year after 240 days of service. You can carry forward up to 30 days. Apply at least seven days before a planned holiday.

# Holidays between leave days
A holiday or week-off between two days of earned leave counts as leave. It does not count for casual or sick leave.

# Cancelling leave
You can cancel approved leave, even after it has started. The days go back to your balance."""),
    ("ATTEND", "Attendance and working hours policy", "Attendance", """# Recording attendance
Punch in when you start and punch out when you finish. At sites, use the shared phone at the gate with your face, or your worker code.

# Late arrival
There are ten minutes of grace. Every third late arrival in a month counts as half a day.

# Missing punch
Send an attendance correction within two days. If payroll is already locked, an approved correction is paid with the next salary.

# Overtime
Overtime must be approved by your manager. It is paid at twice the ordinary rate."""),
    ("CONDUCT", "Code of conduct", "Conduct", """# What we expect
Treat everyone with respect. Follow safety rules. Protect company property and information.

# Conflict of interest
Tell HR before you take other paid work, or if a relative works for a supplier you deal with.

# Gifts
Do not accept cash. You may accept small gifts worth up to 1,000 rupees. Tell your manager about them.

# Reporting a concern
Raise a grievance in the HR system. Only you, the investigator and the HR head can see it. Nobody may be punished for raising a concern in good faith."""),
    ("POSH", "Prevention of sexual harassment policy", "Conduct", """# Our promise
Sexual harassment is not tolerated at any workplace, site, vehicle or company event.

# How to complain
Write to the Internal Committee within three months of the incident, or raise a complaint in the HR system. The committee finishes its inquiry within 90 days.

# Confidentiality
Names and details are confidential. Sharing them is misconduct."""),
    ("SAFETY", "Site health and safety policy", "Safety", """# Before you start work
Complete the safety induction. Wear a helmet, safety shoes and a reflective jacket at all times on site.

# Working at height
Use a full-body harness above 1.8 metres. A permit is needed for each shift.

# Accidents and near misses
Tell your supervisor at once. Every accident and near miss is recorded on the same day."""),
    ("TRAVEL", "Travel and expense policy", "Travel", """# Before you travel
Send a travel request and wait for approval. You can ask for an advance.

# Claims
Send claims within 30 days, with bills. Local travel is limited to 3,000 rupees a month. Hotel limits depend on your grade.

# What is not paid
Fines, alcohol, personal calls and claims without a bill above 500 rupees."""),
    ("DATA", "Data protection policy", "Data protection", """# What we keep
We keep the personal data needed to employ and pay you. We store only the last four digits of your Aadhaar number.

# Your rights
You can download your data, ask for a correction, or ask for data to be deleted when the law no longer requires us to keep it. Use My data in the HR system.

# Face recognition
The shared site phone uses your face only if you agree. You can withdraw at any time and use your worker code."""),
    ("EXIT", "Resignation and exit policy", "Exit", """# Notice
Your notice period is in your appointment letter: 30 days for most grades and 60 to 90 days for senior grades. Pay is recovered for notice that is not served, unless HR waives it.

# Handover
Hand over work, tools, laptop, ID card and safety equipment before your last day.

# Final settlement
Your final settlement covers unpaid salary, unused earned leave, gratuity if you qualify, and any dues. It is paid soon after your last working day."""),
    ("GRIEV", "Grievance policy", "Grievance", """# Raising a grievance
You can raise a grievance about pay, conditions, treatment or safety. You get a reply within seven days and a decision within 30 days.

# Appeal
If you do not agree with the decision, you can appeal once to the HR head."""),
]
ARTICLES = [
    ("How do I correct a missing punch?", "Attendance", "Open **My attendance**, choose the day marked *Missing punch*, enter the right time and give a reason. Your manager approves it.", "en"),
    ("Why is my net pay different this month?", "Payroll", "Open **My pay** and select the payslip. Every line shows how it was calculated. The usual reasons are unpaid days, overtime, tax, or professional tax, which is taken twice a year in Tamil Nadu.", "en"),
    ("How do I download my payslip?", "Payroll", "Open **My pay**, select the month and press **Download PDF**.", "en"),
    ("விடுப்புக்கு எப்படி விண்ணப்பிப்பது?", "Leave", "**விடுப்பு** பக்கத்தைத் திறந்து, விடுப்பு வகையையும் தேதிகளையும் தேர்ந்தெடுத்து, **அனுப்பு** என்பதை அழுத்தவும். உங்கள் மேலாளர் ஒப்புதல் அளிப்பார்.", "ta"),
    ("छुट्टी के लिए आवेदन कैसे करें?", "Leave", "**छुट्टी** पेज खोलें, छुट्टी का प्रकार और तारीखें चुनें, फिर **भेजें** दबाएँ। आपके मैनेजर इसे मंज़ूर करेंगे।", "hi"),
]
JOBS = [("Site engineer", "SE", "PROJ", ["AutoCAD", "Site supervision", "Concrete", "MS Project"], 3), ("Quality inspector", "QI", "QUAL", ["ISO 9001", "Vernier", "SPC"], 2), ("Accounts executive", "EXE", "FIN", ["Tally", "GST", "Excel"], 2), ("Safety officer", "SO", "EHS", ["NEBOSH", "Risk assessment", "Permit to work"], 4), ("Machine operator", "OPR", "PROD", ["Injection moulding", "Preventive maintenance"], 1),
        ("HR executive", "EXE", "HR", ["Payroll", "Labour law", "Excel"], 2), ("Project manager", "MGR", "PROJ", ["Contracts", "Planning", "MS Project"], 8), ("Facility supervisor", "SUP", "FAC", ["Housekeeping", "Vendor management"], 3)]
COURSES = [("SAFE", "Site safety induction", "safety", True, 12, [("What must you wear on site at all times?", ["Helmet, safety shoes and reflective jacket", "Only a helmet", "Nothing special"], 0), ("Above what height do you need a harness?", ["1.8 metres", "5 metres", "10 metres"], 0), ("When do you report a near miss?", ["The same day", "At the end of the month", "Never"], 0)],
            [("Protective equipment", "Wear a helmet, safety shoes and a reflective jacket at all times. Check them before every shift."), ("Working at height", "Use a full-body harness above 1.8 metres. Get a permit for each shift."), ("Near misses", "Report every near miss on the same day. It helps to prevent the next accident.")]),
           ("POSH", "Prevention of sexual harassment", "compliance", True, 12, [("Who receives a complaint?", ["The Internal Committee", "Any colleague", "The security desk"], 0), ("Can the details be shared with your team?", ["No, they are confidential", "Yes"], 0)],
            [("What counts as harassment", "Unwelcome touch, remarks, messages or pictures of a sexual nature. It is judged by its effect, not its intent."), ("How to complain", "Write to the Internal Committee within three months.")]),
           ("EXCEL", "Excel for reports", "technical", False, None, [], [("Tables and filters", "Turn a list into a table with Ctrl+T. Use the arrows to filter."), ("Pivot tables", "Select the table and choose Insert, then PivotTable.")]),
           ("LEAD", "First-time supervisor", "behavioural", False, None, [], [("From colleague to supervisor", "Agree on goals, give feedback early and listen first.")])]
RESUME = """{name}
Email: {email}
Phone: {phone}
{years} years of experience as {title}
Skills: {skills}
Worked at {employer} from {start} to 2026. {work}
Education: {degree}
"""

# Invented details of a person who has accepted an offer.
JOINING = {"birth_date": "1998-05-05", "gender": "female", "marital_status": "single", "parent_name": "Kumar Example", "parent": "father", "blood_group": "O+", "permanent_address": "1 Lake Road, Chennai 600001", "emergency_name": "Kumar Example", "emergency_relation": "Father", "emergency_phone": "9000000011",
           "pan": "ABCDE1234F", "aadhaar_last4": "1234", "uan": "", "bank_name": "Example Bank", "account_number": "123456789012", "ifsc": "EXAM0001234"}
