"""Recruiter knowledge: skills vocabulary, role catalog, US-market signals (sponsorship, seniority)."""
from __future__ import annotations

import re

SKILLS = sorted(set("""
python java javascript typescript c++ c# go golang rust ruby php scala kotlin swift r matlab sql nosql bash
react angular vue next.js node.js express django flask fastapi spring .net rails graphql rest grpc html css tailwind
aws azure gcp google cloud docker kubernetes terraform ansible jenkins ci/cd github actions linux git microservices
serverless lambda ec2 s3 redshift bigquery snowflake databricks spark pyspark hadoop kafka airflow dbt etl elt
postgresql mysql mongodb redis elasticsearch dynamodb cassandra oracle sql server
machine learning deep learning nlp computer vision llm generative ai pytorch tensorflow keras scikit-learn pandas numpy
statistics a/b testing experimentation regression forecasting time series data visualization tableau power bi looker
excel vba data analysis data modeling data warehousing data engineering data science analytics mlops feature engineering
product management roadmap agile scrum kanban jira confluence user research ux ui figma sketch wireframing prototyping
stakeholder management requirements gathering product strategy go-to-market okrs kpis sql analytics
financial modeling valuation dcf accounting gaap ifrs audit tax fp&a budgeting forecasting variance analysis
private equity private credit investment banking credit analysis underwriting portfolio management risk management
bloomberg capital iq factset quickbooks sap netsuite salesforce hubspot crm erp
marketing seo sem content marketing social media email marketing google analytics paid media copywriting branding
sales business development account management customer success lead generation negotiation cold calling
project management pmp six sigma lean operations supply chain logistics procurement inventory vendor management
hr recruiting talent acquisition onboarding payroll benefits administration employee relations hris workday
cybersecurity network security siem soc penetration testing iam compliance nist iso 27001 soc 2 hipaa gdpr
networking tcp/ip cisco active directory itil help desk technical support windows server vmware
autocad solidworks matlab simulink cad cam plc electrical engineering mechanical engineering civil engineering
healthcare clinical epic ehr patient care nursing pharmacy public health biostatistics sas spss stata
communication leadership teamwork problem solving presentation public speaking mentoring cross-functional
qa testing selenium cypress playwright unit testing test automation devops sre observability prometheus grafana
mobile ios android react native flutter embedded systems firmware iot blockchain solidity
""".replace("\n", " ").split(" ")) - {""})

# multi-word skills need to be matched as phrases
PHRASES = [
    "machine learning", "deep learning", "computer vision", "generative ai", "google cloud", "github actions",
    "sql server", "data visualization", "data analysis", "data modeling", "data warehousing", "data engineering",
    "data science", "feature engineering", "power bi", "a/b testing", "time series", "product management",
    "user research", "stakeholder management", "requirements gathering", "product strategy", "go-to-market",
    "financial modeling", "variance analysis", "private equity", "private credit", "investment banking",
    "credit analysis", "portfolio management", "risk management", "capital iq", "content marketing",
    "social media", "email marketing", "google analytics", "paid media", "business development",
    "account management", "customer success", "lead generation", "cold calling", "project management",
    "six sigma", "supply chain", "vendor management", "talent acquisition", "employee relations", "benefits administration",
    "network security", "penetration testing", "iso 27001", "soc 2", "active directory", "help desk",
    "technical support", "windows server", "electrical engineering", "mechanical engineering", "civil engineering",
    "patient care", "public health", "problem solving", "public speaking", "unit testing", "test automation",
    "react native", "embedded systems", "scikit-learn", "next.js", "node.js", "ci/cd", "fp&a", "tcp/ip",
]
# Words that only make sense inside a phrase ("machine", "data", "management") are not skills alone.
_KEEP_ALONE = {"sql", "marketing", "sales", "analytics", "forecasting", "budgeting", "audit", "accounting", "operations",
               "compliance", "leadership", "recruiting", "networking", "healthcare", "statistics", "agile", "seo", "crm",
               "excel", "python", "aws", "react", "logistics", "procurement", "inventory", "cybersecurity", "valuation"}
_PHRASE_WORDS = {w for p in PHRASES for w in p.split()}
SINGLE = [s for s in SKILLS if " " not in s and (s not in _PHRASE_WORDS or s in _KEEP_ALONE)]

# Role catalog used when AI is off. keywords -> evidence that the resume fits the role.
ROLES = {
    "Software Engineer": ("Engineering", "python java javascript typescript c++ go git sql rest microservices algorithms"),
    "Backend Engineer": ("Engineering", "python java go node.js django spring postgresql rest microservices aws docker"),
    "Frontend Engineer": ("Engineering", "javascript typescript react angular vue html css figma next.js"),
    "Full Stack Engineer": ("Engineering", "javascript typescript react node.js python sql rest aws docker"),
    "Mobile Engineer": ("Engineering", "ios android swift kotlin react native flutter mobile"),
    "DevOps Engineer": ("Engineering", "aws azure docker kubernetes terraform ci/cd jenkins linux ansible"),
    "Site Reliability Engineer": ("Engineering", "kubernetes linux observability prometheus grafana aws python go sre"),
    "Cloud Engineer": ("Engineering", "aws azure gcp terraform docker kubernetes networking linux serverless"),
    "QA Automation Engineer": ("Engineering", "selenium cypress playwright test automation qa python java ci/cd"),
    "Embedded Software Engineer": ("Engineering", "c c++ embedded systems firmware iot linux electrical engineering"),
    "Machine Learning Engineer": ("Data & AI", "python machine learning pytorch tensorflow mlops docker aws scikit-learn"),
    "AI Engineer": ("Data & AI", "llm generative ai python nlp pytorch rest aws machine learning"),
    "Data Scientist": ("Data & AI", "python r statistics machine learning sql pandas scikit-learn a/b testing"),
    "Data Analyst": ("Data & AI", "sql excel tableau power bi python data analysis data visualization statistics"),
    "Business Intelligence Analyst": ("Data & AI", "sql tableau power bi looker data modeling excel kpis"),
    "Data Engineer": ("Data & AI", "python sql spark airflow kafka etl snowflake databricks aws dbt"),
    "Analytics Engineer": ("Data & AI", "sql dbt snowflake data modeling looker python airflow"),
    "Product Manager": ("Product", "product management roadmap agile user research stakeholder management sql jira"),
    "Technical Product Manager": ("Product", "product management api rest agile jira sql aws roadmap"),
    "Product Analyst": ("Product", "sql a/b testing analytics excel tableau product strategy python"),
    "Associate Product Manager": ("Product", "product management agile user research jira sql analytics"),
    "Program Manager": ("Product", "project management stakeholder management agile jira roadmap cross-functional"),
    "UX Designer": ("Design", "figma ux ui user research wireframing prototyping sketch"),
    "Product Designer": ("Design", "figma ux ui prototyping user research design systems"),
    "Business Analyst": ("Business", "requirements gathering sql excel jira stakeholder management data analysis agile"),
    "Financial Analyst": ("Finance", "financial modeling excel fp&a budgeting forecasting variance analysis accounting"),
    "FP&A Analyst": ("Finance", "fp&a budgeting forecasting variance analysis excel financial modeling"),
    "Investment Banking Analyst": ("Finance", "financial modeling valuation dcf excel investment banking capital iq"),
    "Credit Analyst": ("Finance", "credit analysis underwriting financial modeling excel risk management"),
    "Private Credit Associate": ("Finance", "private credit underwriting credit analysis financial modeling valuation"),
    "Private Equity Associate": ("Finance", "private equity valuation dcf financial modeling due diligence"),
    "Risk Analyst": ("Finance", "risk management sql excel statistics python compliance"),
    "Accountant": ("Finance", "accounting gaap audit tax excel quickbooks netsuite"),
    "Auditor": ("Finance", "audit accounting gaap compliance excel sox"),
    "Quantitative Analyst": ("Finance", "python statistics r matlab time series machine learning"),
    "Management Consultant": ("Business", "excel powerpoint stakeholder management strategy data analysis presentation"),
    "Operations Analyst": ("Operations", "operations excel sql process improvement data analysis lean"),
    "Operations Manager": ("Operations", "operations leadership process improvement kpis budgeting vendor management"),
    "Supply Chain Analyst": ("Operations", "supply chain logistics procurement inventory excel sap sql"),
    "Project Manager": ("Operations", "project management pmp agile scrum stakeholder management budgeting jira"),
    "Marketing Manager": ("Marketing", "marketing seo sem content marketing google analytics branding paid media"),
    "Digital Marketing Specialist": ("Marketing", "seo sem social media google analytics email marketing paid media"),
    "Growth Marketing Analyst": ("Marketing", "a/b testing sql google analytics paid media email marketing analytics"),
    "Content Strategist": ("Marketing", "content marketing copywriting seo social media branding"),
    "Sales Development Representative": ("Sales", "sales lead generation cold calling crm salesforce communication"),
    "Account Executive": ("Sales", "sales negotiation account management crm salesforce business development"),
    "Customer Success Manager": ("Sales", "customer success account management crm communication onboarding"),
    "Solutions Engineer": ("Sales", "technical support sales presentation api rest python cloud"),
    "HR Generalist": ("People", "hr employee relations onboarding benefits payroll hris"),
    "Recruiter": ("People", "recruiting talent acquisition sourcing communication hris"),
    "Cybersecurity Analyst": ("Security", "cybersecurity siem soc network security iam compliance nist"),
    "IT Support Specialist": ("IT", "help desk technical support windows server active directory networking itil"),
    "Network Engineer": ("IT", "networking cisco tcp/ip network security linux"),
    "Systems Administrator": ("IT", "linux windows server active directory vmware networking bash"),
    "Mechanical Engineer": ("Engineering (Physical)", "mechanical engineering solidworks autocad cad matlab"),
    "Electrical Engineer": ("Engineering (Physical)", "electrical engineering plc matlab simulink embedded systems"),
    "Civil Engineer": ("Engineering (Physical)", "civil engineering autocad project management"),
    "Healthcare Data Analyst": ("Healthcare", "sql healthcare epic ehr data analysis tableau hipaa"),
    "Clinical Research Coordinator": ("Healthcare", "clinical healthcare patient care compliance communication"),
    "Biostatistician": ("Healthcare", "biostatistics sas r statistics clinical public health"),
}

LEVEL_WORDS = {
    "intern": 0, "internship": 0, "new grad": 0, "entry": 0, "junior": 1, "associate": 1,
    "ii": 2, "mid": 2, "senior": 4, "sr": 4, "staff": 6, "lead": 5, "principal": 8, "manager": 5,
    "director": 8, "head of": 9, "vp": 10, "vice president": 10,
}

# Employer *policy* - often flexible for a strong candidate (recruiters do make exceptions).
_NO_SPONSOR = [
    r"(?:not|unable to|cannot|can ?not|won'?t|will not|do(?:es)? not|are not able to)\s+(?:currently\s+)?(?:able to\s+)?(?:offer|provide|support|sponsor)\w*\s+(?:\w+\s+){0,3}(?:visa|sponsorship|h-?1b)",
    r"(?:not|unable to|cannot|will not|do(?:es)? not)\s+sponsor",
    r"without\s+(?:the\s+)?(?:need\s+for\s+)?(?:current\s+or\s+future\s+|future\s+|any\s+)?(?:employer\s+|visa\s+)?sponsorship",
    r"sponsorship\s+(?:is\s+)?not\s+(?:available|offered|provided)",
    r"no\s+(?:visa\s+)?sponsorship",
    r"green card holders?\s+(?:and|or|only)",
    r"(?:us|u\.s\.) citizens? (?:or|and) (?:permanent residents?|green card)",
]
# *Legal* requirement (security clearance, export control, federal) - generally cannot be waived.
_CITIZEN_ONLY = [
    r"must\s+be\s+(?:a\s+)?u\.?s\.?\s+citizen(?!s? or)",
    r"u\.?s\.?\s+citizens?\s+only",
    r"u\.?s\.?\s+citizenship\s+(?:is\s+)?required",
    r"(?:active|current)\s+(?:secret|top secret|ts/sci|security)\s+clearance",
    r"ability to obtain (?:and maintain )?(?:a )?(?:security )?clearance",
    r"\bitar\b",
]
_YES_SPONSOR = [
    r"(?:will|can|able to|happy to|do)\s+(?:provide\s+|offer\s+)?sponsor",
    r"visa\s+sponsorship\s+(?:is\s+)?(?:available|offered|provided)",
    r"sponsorship\s+(?:is\s+)?available",
    r"h-?1b\s+(?:transfer|sponsorship)\s+(?:available|welcome|supported)",
]


def sponsorship_signal(text: str) -> str:
    """'citizen' = citizenship/clearance legally required, 'no' = says it won't sponsor (policy),
    'yes' = offers sponsorship, '' = not mentioned (the most common case)."""
    t = (text or "").lower()
    legal = re.search(r"clearance|\bitar\b|export control", t)
    if not legal and re.search(r"green card|permanent resident", t) and re.search(r"citizen|sponsor", t):
        return "no"  # "citizens or green card holders only" is a hiring policy, not a legal bar
    for p in _CITIZEN_ONLY:
        if re.search(p, t):
            return "citizen"
    for p in _NO_SPONSOR:
        if re.search(p, t):
            return "no"
    for p in _YES_SPONSOR:
        if re.search(p, t):
            return "yes"
    return ""


def extract_skills(text: str) -> list[str]:
    t = " " + re.sub(r"\s+", " ", (text or "").lower()) + " "
    found = []
    for p in PHRASES:
        if p in t:
            found.append(p)
    for s in SINGLE:
        if len(s) <= 2 and s not in ("go", "r", "c", "ai", "ui", "ux", "qa", "hr"):
            continue
        pat = r"(?<![a-z0-9+#])" + re.escape(s) + r"(?![a-z0-9+#])"
        if s in ("go", "r", "c"):
            # only count when written like a language list: "Go," "R," etc. Avoid "go to"
            pat = r"(?<![a-z0-9])" + re.escape(s) + r"(?=[,/;)])"
        if re.search(pat, t):
            found.append(s)
    return sorted(set(found))


def years_required(text: str) -> int | None:
    m = re.findall(r"(\d{1,2})\s*\+?\s*(?:-\s*\d+\s*)?(?:years|yrs)", (text or "").lower())
    vals = [int(x) for x in m if 0 < int(x) < 25]
    return min(vals) if vals else None


def title_level(title: str) -> int:
    t = (title or "").lower()
    lvl = 2
    for w, v in LEVEL_WORDS.items():
        if re.search(r"\b" + re.escape(w) + r"\b", t):
            lvl = v if w in ("intern", "internship", "new grad", "entry", "junior") else max(lvl, v)
            if v <= 1:
                return v
    return lvl


US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR "
    "PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()
US_WORDS = [
    "united states", "usa", "u.s.", "us-", "us remote", "remote - us", "remote, us", "americas", "north america",
    "new york", "san francisco", "seattle", "austin", "boston", "chicago", "los angeles", "atlanta", "denver",
    "dallas", "houston", "miami", "washington", "philadelphia", "phoenix", "san jose", "san diego", "portland",
    "minneapolis", "charlotte", "raleigh", "nashville", "pittsburgh", "detroit", "columbus", "salt lake",
]
NON_US = ["india", "canada", "united kingdom", "london", "germany", "berlin", "ireland", "dublin", "singapore",
          "australia", "japan", "brazil", "mexico", "poland", "netherlands", "amsterdam", "france", "paris",
          "spain", "israel", "toronto", "vancouver", "bangalore", "bengaluru", "hyderabad", "emea", "apac", "europe"]


def is_us_location(loc: str) -> bool:
    l = (loc or "").lower()
    if not l.strip():
        return True
    if any(w in l for w in US_WORDS):
        return True
    if re.search(r",\s*(" + "|".join(US_STATES) + r")\b", loc or ""):
        return True
    if any(w in l for w in NON_US):
        return False
    if "remote" in l or "anywhere" in l:
        return True
    return False


SITUATIONS = {
    "intl_masters": "International student - recently finished a Master's (F-1 OPT / STEM OPT)",
    "new_grad": "Recent college graduate (US work authorized)",
    "laid_off": "Experienced professional - recently laid off",
    "career_change": "Career changer",
    "employed": "Currently employed - exploring quietly",
    "student": "Current student - looking for internships",
}
