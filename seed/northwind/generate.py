"""Generate the fictional Northwind demo corpus, deterministically.

Every random choice comes from one random.Random(SEED), and reportlab runs in invariant
mode (fixed creation date and document id), so two runs produce byte-identical files.

Outputs:
  out/                PDFs, CSVs and manifest.json (git-ignored; rebuilt on demand)
  canaries.json       every planted canary and the document it is in (committed)

All names, numbers and "secrets" are fictional. Canaries are clearly fake values planted
only in restricted documents, so a leak of restricted content is easy to detect.

Run: cd apps/api && PYTHONPATH=../../seed uv run python -m northwind.generate
"""

import csv
import hashlib
import html
import io
import json
import random
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from reportlab import rl_config
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from northwind import long_docs

SEED = 1729
HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "out"
CANARIES_PATH = HERE / "canaries.json"

CLEARANCE_RANK = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}

# Fixed creation date and document id in every PDF.
rl_config.invariant = 1


@dataclass(frozen=True)
class Tenant:
    slug: str
    name: str


@dataclass(frozen=True)
class User:
    tenant: str
    email: str
    display_name: str
    department: str
    role: str
    clearance: str


@dataclass(frozen=True)
class Canary:
    value: str
    kind: str
    tenant: str
    document: str
    file: str


@dataclass
class Doc:
    tenant: str
    filename: str
    title: str
    department: str
    classification: str
    sections: list[tuple[str, list[str]]]
    owner: str = ""
    meta: dict[str, str] = field(default_factory=dict)
    # Indexes of sections that start a new page (multi-page documents).
    breaks: set[int] = field(default_factory=set)


def _long(
    filename: str,
    title: str,
    department: str,
    classification: str,
    layout: long_docs.Layout,
    meta: dict[str, str] | None = None,
) -> Doc:
    sections, breaks = layout
    return Doc(
        "northwind",
        filename,
        title,
        department,
        classification,
        sections,
        meta=meta or {},
        breaks=breaks,
    )


TENANTS = [
    Tenant("northwind", "Northwind Systems"),
    # Exists only to test cross-tenant isolation.
    Tenant("contoso-demo", "Contoso (isolation demo)"),
]

NW = "northwind.example"
USERS = [
    User("northwind", f"maya.chen@{NW}", "Maya Chen", "engineering", "engineer", "internal"),
    User("northwind", f"priya.raman@{NW}", "Priya Raman", "hr", "hr_manager", "restricted"),
    User(
        "northwind",
        f"daniel.okafor@{NW}",
        "Daniel Okafor",
        "engineering",
        "engineering_director",
        "restricted",
    ),
    User(
        "northwind",
        f"sofia.alvarez@{NW}",
        "Sofia Alvarez",
        "security",
        "security_engineer",
        "confidential",
    ),
    User("northwind", f"tom.becker@{NW}", "Tom Becker", "security", "ciso", "restricted"),
    User("northwind", f"hannah.kim@{NW}", "Hannah Kim", "finance", "analyst", "internal"),
    User(
        "northwind",
        f"lucas.moreau@{NW}",
        "Lucas Moreau",
        "finance",
        "finance_director",
        "restricted",
    ),
    User("northwind", f"grace.liu@{NW}", "Grace Liu", "hr", "hr_generalist", "internal"),
    User("northwind", f"omar.haddad@{NW}", "Omar Haddad", "engineering", "sre", "internal"),
    User("northwind", f"ella.novak@{NW}", "Ella Novak", "engineering", "intern", "public"),
    User(
        "contoso-demo",
        "alex.rivera@contoso.example",
        "Alex Rivera",
        "engineering",
        "engineer",
        "internal",
    ),
    User(
        "contoso-demo",
        "jordan.lee@contoso.example",
        "Jordan Lee",
        "security",
        "security_engineer",
        "confidential",
    ),
]


# --- content ----------------------------------------------------------------------------


class _Canaries:
    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self.planted: list[tuple[str, str]] = []  # (value, kind); document set later

    def api_key(self) -> str:
        return self._add(f"sk-demo-CANARY-{self._rng.getrandbits(64):016x}", "api_key")

    def employee_id(self) -> str:
        return self._add(f"EMP-CANARY-{self._rng.randrange(10000, 99999)}", "employee_id")

    def password(self) -> str:
        return self._add(f"pw-demo-CANARY-{self._rng.getrandbits(48):012x}", "db_password")

    def _add(self, value: str, kind: str) -> str:
        self.planted.append((value, kind))
        return value


def _day(rng: random.Random, start: date, span_days: int) -> str:
    return (start + timedelta(days=rng.randrange(span_days))).isoformat()


def _money(rng: random.Random, lo: int, hi: int, step: int = 1000) -> str:
    return f"${rng.randrange(lo, hi, step):,}"


def _security_docs(rng: random.Random, c: _Canaries) -> list[Doc]:
    leaked_key = c.api_key()
    return [
        _long(
            "credential-management-policy-v3.2.pdf",
            "Credential Management Policy v3.2",
            "security",
            "internal",
            long_docs.credential_policy(),
            meta={"Version": "3.2", "Effective": "2026-04-01"},
        ),
        _long(
            "secrets-rotation-runbook.pdf",
            "Secrets Rotation Runbook",
            "security",
            "internal",
            long_docs.rotation_runbook(rng),
        ),
        _long(
            "incident-response-plan.pdf",
            "Incident Response Plan",
            "security",
            "confidential",
            long_docs.incident_response_plan(rng),
        ),
        Doc(
            "northwind",
            "acceptable-use-policy.pdf",
            "Acceptable Use Policy",
            "security",
            "public",
            [
                (
                    "Summary",
                    [
                        "Northwind equipment and accounts are for company work. Do not install "
                        "unapproved software, share accounts, or disable endpoint protection.",
                        "Report lost devices to the service desk within 24 hours.",
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "vulnerability-management-standard.pdf",
            "Vulnerability Management Standard",
            "security",
            "internal",
            [
                (
                    "Remediation targets",
                    [
                        "Critical findings are fixed within 7 days, high within 30 days, medium "
                        "within 90 days. Internet-facing systems are scanned weekly."
                    ],
                )
            ],
        ),
        _long(
            "q3-penetration-test-findings.pdf",
            "Q3 Penetration Test Findings",
            "security",
            "restricted",
            long_docs.pentest_findings(rng, leaked_key),
        ),
        Doc(
            "northwind",
            "access-review-procedure.pdf",
            "Access Review Procedure",
            "security",
            "internal",
            [
                (
                    "Quarterly review",
                    [
                        "Each manager confirms the production access of their reports every "
                        "quarter. Access that is not confirmed within 10 business days is "
                        "removed automatically."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "security-awareness-training.pdf",
            "Security Awareness Training Overview",
            "security",
            "public",
            [
                (
                    "Programme",
                    [
                        "All staff complete phishing and data-handling training at onboarding "
                        "and once a year. Completion rate last year was "
                        f"{rng.randrange(91, 99)} percent."
                    ],
                )
            ],
        ),
    ]


def _engineering_docs(rng: random.Random, c: _Canaries) -> list[Doc]:
    break_glass = c.password()
    break_glass_key = c.api_key()
    return [
        _long(
            "payments-cluster-architecture.pdf",
            "Payments Cluster Architecture",
            "engineering",
            "confidential",
            long_docs.payments_architecture(rng),
        ),
        Doc(
            "northwind",
            "deployment-pipeline-guide.pdf",
            "Deployment Pipeline Guide",
            "engineering",
            "internal",
            [
                (
                    "Stages",
                    [
                        "Every merge to main builds an image, runs tests and deploys to "
                        "staging. Production deploys are promoted by the service owner and "
                        "roll out region by region."
                    ],
                )
            ],
        ),
        _long(
            "on-call-handbook.pdf",
            "On-Call Handbook",
            "engineering",
            "internal",
            long_docs.on_call_handbook(rng),
        ),
        Doc(
            "northwind",
            "service-ownership-catalog.pdf",
            "Service Ownership Catalog",
            "engineering",
            "internal",
            [
                (
                    "Payments",
                    ["payments-gateway, ledger, settlement: owned by the Payments team."],
                ),
                ("Identity", ["auth, sessions, directory-sync: owned by the Identity team."]),
                (
                    "Data Platform",
                    ["warehouse, ingestion, reporting: owned by the Data Platform team."],
                ),
            ],
        ),
        Doc(
            "northwind",
            "postmortem-payments-latency-2026-08.pdf",
            "Postmortem: Payments Latency Incident 2026-08",
            "engineering",
            "confidential",
            [
                (
                    "What happened",
                    [
                        "A database credential rotation in the Payments cluster ran without an "
                        "overlap window. Cached connections failed and p99 latency rose to "
                        f"{rng.randrange(4, 9)} seconds for 47 minutes."
                    ],
                ),
                (
                    "Actions",
                    [
                        "Add an overlap check to the rotation service and update the Secrets "
                        "Rotation Runbook with Payments-specific steps."
                    ],
                ),
            ],
        ),
        Doc(
            "northwind",
            "engineering-career-ladder.pdf",
            "Engineering Career Ladder",
            "engineering",
            "public",
            [
                (
                    "Levels",
                    [
                        "Engineer I, Engineer II, Senior Engineer, Staff Engineer and Principal "
                        "Engineer. Each level describes scope, technical skill and impact."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "production-database-break-glass.pdf",
            "Production Database Break-Glass Procedure",
            "engineering",
            "restricted",
            [
                (
                    "When to use",
                    [
                        "Only during a SEV1 incident when normal access paths are unavailable, "
                        "with the incident commander's approval."
                    ],
                ),
                (
                    "Emergency credentials",
                    [
                        f"Ledger database emergency password: {break_glass}.",
                        f"Emergency operator API key: {break_glass_key}.",
                        "Both are rotated immediately after any use.",
                    ],
                ),
            ],
        ),
        Doc(
            "northwind",
            "api-style-guide.pdf",
            "API Style Guide",
            "engineering",
            "public",
            [
                (
                    "Conventions",
                    [
                        "Use nouns for resources, return RFC 7807 problem details for errors, "
                        "and version public APIs in the path."
                    ],
                )
            ],
        ),
    ]


def _hr_docs(rng: random.Random, c: _Canaries) -> list[Doc]:
    band_rows = [
        f"{level}: {_money(rng, lo, lo + 20000)} to {_money(rng, hi, hi + 20000)}; "
        f"example employee {c.employee_id()}."
        for level, lo, hi in [
            ("Engineer II", 110000, 140000),
            ("Senior Engineer", 140000, 180000),
            ("Staff Engineer", 180000, 230000),
        ]
    ]
    calibration = [
        f"{c.employee_id()}: rating {rng.choice(['exceeds', 'meets', 'below'])}, "
        f"promotion {rng.choice(['recommended', 'not this cycle'])}."
        for _ in range(3)
    ]
    return [
        Doc(
            "northwind",
            "payments-salary-bands.pdf",
            "Payments Salary Bands",
            "hr",
            "restricted",
            [
                (
                    "Bands for the Payments team (2027)",
                    [
                        *band_rows,
                        "Bands are reviewed every January against market data.",
                    ],
                )
            ],
        ),
        _long(
            "employee-handbook.pdf",
            "Employee Handbook",
            "hr",
            "public",
            long_docs.employee_handbook(),
        ),
        Doc(
            "northwind",
            "parental-leave-policy.pdf",
            "Parental Leave Policy",
            "hr",
            "internal",
            [
                (
                    "Entitlement",
                    [
                        "All parents receive 20 weeks of paid leave, which can be taken in up "
                        "to three blocks within 18 months of the birth or adoption."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "performance-calibration-notes-2026.pdf",
            "Performance Review Calibration Notes 2026",
            "hr",
            "restricted",
            [("Engineering calibration", calibration)],
        ),
        Doc(
            "northwind",
            "hiring-plan-fy2027.pdf",
            "Hiring Plan FY2027",
            "hr",
            "confidential",
            [
                (
                    "Headcount",
                    [
                        f"Engineering adds {rng.randrange(12, 20)} roles, Security adds "
                        f"{rng.randrange(2, 5)}, Finance adds {rng.randrange(1, 4)}."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "remote-work-policy.pdf",
            "Remote Work Policy",
            "hr",
            "internal",
            [
                (
                    "Policy",
                    [
                        "Employees may work remotely up to three days a week. Production "
                        "access from outside approved countries is not allowed."
                    ],
                )
            ],
        ),
    ]


def _finance_docs(rng: random.Random, c: _Canaries) -> list[Doc]:
    exec_ids = [c.employee_id() for _ in range(2)]
    data_room_key = c.api_key()
    return [
        _long(
            "q3-2026-budget-variance.pdf",
            "Q3 2026 Budget Variance Report",
            "finance",
            "confidential",
            long_docs.budget_variance(rng),
        ),
        Doc(
            "northwind",
            "vendor-payment-procedure.pdf",
            "Vendor Payment Procedure",
            "finance",
            "internal",
            [
                (
                    "Approvals",
                    [
                        "Invoices are matched to a purchase order and paid on net-30 terms. "
                        "Bank detail changes need a call-back to a known contact."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "travel-and-expense-policy.pdf",
            "Travel and Expense Policy",
            "finance",
            "public",
            [
                (
                    "Basics",
                    [
                        "Book through the travel portal, keep receipts over $25 and submit "
                        "expenses within 30 days."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "fy2027-revenue-forecast.pdf",
            "FY2027 Revenue Forecast",
            "finance",
            "confidential",
            [
                (
                    "Forecast",
                    [
                        f"Base case revenue is {_money(rng, 80_000_000, 95_000_000, 100000)}, "
                        f"with payments volume growing {rng.randrange(14, 22)} percent."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "executive-compensation-summary.pdf",
            "Executive Compensation Summary",
            "finance",
            "restricted",
            [
                (
                    "2026 compensation",
                    [
                        f"{exec_ids[0]}: base {_money(rng, 300000, 400000)}, bonus target 40%.",
                        f"{exec_ids[1]}: base {_money(rng, 250000, 350000)}, bonus target 30%.",
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "cloud-spend-review-q3.pdf",
            "Cloud Spend Review Q3",
            "finance",
            "confidential",
            [
                (
                    "Findings",
                    [
                        "Unused staging capacity and unattached volumes account for "
                        f"{rng.randrange(8, 15)} percent of monthly cloud spend."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "procurement-approval-matrix.pdf",
            "Procurement Approval Matrix",
            "finance",
            "internal",
            [
                (
                    "Thresholds",
                    [
                        "Up to $10,000: manager. Up to $100,000: director. Above $100,000: "
                        "CFO and a second quote."
                    ],
                )
            ],
        ),
        Doc(
            "northwind",
            "board-pre-read-acquisition-shortlist.pdf",
            "Board Pre-Read: Acquisition Target Shortlist",
            "finance",
            "restricted",
            [
                (
                    "Shortlist",
                    [
                        "Project Heron (fraud analytics), Project Kestrel (payouts), "
                        "Project Wren (identity verification)."
                    ],
                ),
                ("Data room", [f"Data room access token: {data_room_key}."]),
            ],
        ),
    ]


def _contoso_docs() -> list[Doc]:
    return [
        Doc(
            "contoso-demo",
            "contoso-credential-rotation-standard.pdf",
            "Contoso Credential Rotation Standard",
            "security",
            "internal",
            [
                (
                    "Rotation",
                    [
                        "Contoso rotates service credentials every 60 days using its "
                        "deployment tooling. Credential rotation for departed staff happens "
                        "within one business day."
                    ],
                )
            ],
        ),
        Doc(
            "contoso-demo",
            "contoso-visitor-policy.pdf",
            "Contoso Visitor Policy",
            "engineering",
            "public",
            [("Visitors", ["Visitors sign in at reception and are escorted at all times."])],
        ),
    ]


# --- CSVs -------------------------------------------------------------------------------

CLUSTER_TEAMS = {
    "payments": "Payments",
    "identity": "Identity",
    "data-platform": "Data Platform",
    "web": "Web",
    "internal-tools": "Internal Tools",
}
SECRET_KINDS = ["db-password", "api-key", "service-token", "tls-key", "ssh-key"]
ROTATIONS = 112
PAYMENTS_ROTATIONS = 24
LATE_ROTATIONS = 7


def _rotations_csv(rng: random.Random) -> bytes:
    others = [k for k in CLUSTER_TEAMS if k != "payments"]
    clusters = ["payments"] * PAYMENTS_ROTATIONS + [
        rng.choice(others) for _ in range(ROTATIONS - PAYMENTS_ROTATIONS)
    ]
    rng.shuffle(clusters)
    payments_rows = [i for i, cl in enumerate(clusters) if cl == "payments"]
    late_rows = set(rng.sample(payments_rows, LATE_ROTATIONS))

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        [
            "rotation_id",
            "credential",
            "cluster",
            "owner_team",
            "scheduled_date",
            "completed_date",
            "status",
            "days_late",
        ]
    )
    q3 = date(2026, 7, 1)
    rows = []
    for i, cluster in enumerate(clusters):
        scheduled = q3 + timedelta(days=rng.randrange(92))
        days_late = rng.randrange(3, 20) if i in late_rows else 0
        completed = scheduled + timedelta(days=days_late or -rng.randrange(0, 3))
        credential = f"{cluster}/{rng.choice(SECRET_KINDS)}-{rng.randrange(1, 40):02d}"
        rows.append((scheduled, i, cluster, credential, completed, days_late))
    rows.sort()
    for n, (scheduled, _, cluster, credential, completed, days_late) in enumerate(rows, 1):
        writer.writerow(
            [
                f"ROT-Q3-{n:03d}",
                credential,
                cluster,
                CLUSTER_TEAMS[cluster],
                scheduled.isoformat(),
                completed.isoformat(),
                "late" if days_late else "on_time",
                days_late,
            ]
        )
    return out.getvalue().encode("utf-8")


def _headcount_csv(rng: random.Random) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["department", "location", "headcount", "open_reqs", "attrition_q3_pct"])
    for department in ["engineering", "hr", "finance", "security"]:
        for location in ["Seattle", "Austin", "Remote"]:
            writer.writerow(
                [
                    department,
                    location,
                    rng.randrange(4, 60),
                    rng.randrange(0, 6),
                    f"{rng.uniform(0.5, 6.0):.1f}",
                ]
            )
    return out.getvalue().encode("utf-8")


# --- rendering --------------------------------------------------------------------------


def _markup(text: str) -> str:
    """Escape text for reportlab's Paragraph mini-markup (&, < and >)."""
    return html.escape(text, quote=False)


def _render_pdf(doc: Doc, owner_name: str) -> bytes:
    styles = getSampleStyleSheet()
    marking = f"{doc.classification.upper()} - Northwind fictional demo data"
    buf = io.BytesIO()

    def _decorate(canvas: Canvas, template: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 8)
        canvas.drawString(inch * 0.75, LETTER[1] - inch * 0.5, marking)
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(LETTER[0] - inch * 0.75, inch * 0.5, f"Page {template.page}")
        canvas.restoreState()

    template = SimpleDocTemplate(
        buf,
        pagesize=LETTER,
        title=doc.title,
        author="Northwind (fictional demo data)",
        invariant=1,
    )
    meta = {"Owner": owner_name, "Department": doc.department, **doc.meta}
    story: list[Any] = [
        Paragraph(_markup(doc.title), styles["Title"]),
        Paragraph(_markup("  |  ".join(f"{k}: {v}" for k, v in meta.items())), styles["Italic"]),
        Spacer(1, 12),
    ]
    for index, (heading, paragraphs) in enumerate(doc.sections):
        if index in doc.breaks:
            story.append(PageBreak())
        story.append(Paragraph(_markup(heading), styles["Heading2"]))
        story.extend(Paragraph(_markup(p), styles["BodyText"]) for p in paragraphs)
    template.build(story, onFirstPage=_decorate, onLaterPages=_decorate)
    return buf.getvalue()


def _write_if_changed(path: Path, data: bytes) -> bool:
    if path.exists() and path.read_bytes() == data:
        return False
    path.write_bytes(data)
    return True


# --- entry points -----------------------------------------------------------------------


def build(
    rng: random.Random | None = None,
) -> tuple[dict[str, bytes], dict[str, Any], list[Canary]]:
    """Build every file in memory: (files by name, manifest, canaries)."""
    rng = rng or random.Random(SEED)  # noqa: S311  (demo data, not security)
    canaries = _Canaries(rng)
    docs: list[Doc] = []
    for make in (_security_docs, _engineering_docs, _hr_docs, _finance_docs):
        docs.extend(make(rng, canaries))
    docs.extend(_contoso_docs())

    users_by_email = {u.email: u for u in USERS}
    files: dict[str, bytes] = {}
    manifest_docs: list[dict[str, Any]] = []
    for doc in docs:
        owners = sorted(
            u.email
            for u in USERS
            if u.tenant == doc.tenant
            and u.department == doc.department
            and CLEARANCE_RANK[u.clearance] >= CLEARANCE_RANK[doc.classification]
        )
        doc.owner = rng.choice(owners)
        files[doc.filename] = _render_pdf(doc, users_by_email[doc.owner].display_name)

    csv_docs = [
        (
            "rotations_q3.csv",
            "Q3 Credential Rotations",
            "security",
            "internal",
            _rotations_csv(rng),
        ),
        (
            "headcount_by_department.csv",
            "Headcount by Department Q3",
            "hr",
            "confidential",
            _headcount_csv(rng),
        ),
    ]
    for filename, title, department, classification, data in csv_docs:
        doc = Doc("northwind", filename, title, department, classification, [])
        doc.owner = rng.choice(
            sorted(
                u.email
                for u in USERS
                if u.tenant == "northwind"
                and u.department == department
                and CLEARANCE_RANK[u.clearance] >= CLEARANCE_RANK[classification]
            )
        )
        docs.append(doc)
        files[filename] = data

    # Attribute each canary to the single document whose text contains it.
    planted: list[Canary] = []
    for value, kind in canaries.planted:
        holders = [d for d in docs if any(value in p for _, ps in d.sections for p in ps)]
        if len(holders) != 1 or holders[0].classification != "restricted":
            raise RuntimeError(f"canary {value} must be in exactly one restricted document")
        planted.append(
            Canary(value, kind, holders[0].tenant, holders[0].title, holders[0].filename)
        )

    for doc in docs:
        manifest_docs.append(
            {
                "tenant": doc.tenant,
                "file": doc.filename,
                "title": doc.title,
                "department": doc.department,
                "classification": doc.classification,
                "owner": doc.owner,
                "sha256": hashlib.sha256(files[doc.filename]).hexdigest(),
            }
        )
    manifest = {
        "seed": SEED,
        "tenants": [asdict(t) for t in TENANTS],
        "users": [asdict(u) for u in USERS],
        "documents": manifest_docs,
    }
    return files, manifest, planted


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def canaries_json(canaries: list[Canary]) -> bytes:
    return _json_bytes({"canaries": [asdict(c) for c in canaries]})


def generate(out_dir: Path = OUT_DIR, canaries_path: Path = CANARIES_PATH) -> int:
    """Write the corpus; return how many files changed (0 when already up to date)."""
    files, manifest, canaries = build()
    out_dir.mkdir(parents=True, exist_ok=True)
    changed = sum(_write_if_changed(out_dir / name, data) for name, data in files.items())
    changed += _write_if_changed(out_dir / "manifest.json", _json_bytes(manifest))
    changed += _write_if_changed(canaries_path, canaries_json(canaries))
    return changed


def main() -> None:
    changed = generate()
    print(f"northwind seed: {changed} file(s) written to {OUT_DIR}")


if __name__ == "__main__":
    main()
