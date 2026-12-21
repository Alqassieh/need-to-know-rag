"""The longer Northwind documents (3 to 6 pages, several sections each).

Each function returns the sections of one document and the indexes of the sections that
start a new page. All content is fictional. Randomness comes only from the `rng` passed in,
so the output stays deterministic.
"""

import random
from datetime import date, timedelta

Sections = list[tuple[str, list[str]]]
Layout = tuple[Sections, set[int]]

CLUSTERS = {
    "payments": ("Payments", "payments-gateway, ledger and settlement"),
    "identity": ("Identity", "auth, sessions and directory-sync"),
    "data-platform": ("Data Platform", "warehouse, ingestion and reporting"),
    "web": ("Web", "storefront, checkout-ui and the public API edge"),
    "internal-tools": ("Internal Tools", "admin console, feature flags and the service desk"),
}


def credential_policy() -> Layout:
    sections: Sections = [
        (
            "1. Purpose",
            [
                "This policy defines how Northwind creates, stores, rotates and revokes "
                "credentials used by people and services: database passwords, API keys, "
                "service tokens, SSH keys and TLS private keys.",
                "It exists because most of the incidents reviewed in the last two years "
                "involved a credential that was older than it should have been, shared more "
                "widely than necessary, or still valid after its owner had left.",
            ],
        ),
        (
            "2. Scope",
            [
                "It applies to every production and staging system, including the Payments, "
                "Identity and Data Platform clusters, and to every employee and contractor with "
                "access to them. Personal passwords for workforce accounts are covered by the "
                "Acceptable Use Policy instead.",
            ],
        ),
        (
            "3. Storage and handling",
            [
                "Credentials are stored only in the central secrets manager. They must never be "
                "committed to source control, pasted into tickets or chat, sent by email, or "
                "kept in local configuration files.",
                "Each credential has exactly one owning team, recorded in the service ownership "
                "catalog. The owning team decides who may read it and approves every new "
                "consumer.",
                "Applications read credentials at start-up or through the secrets manager's "
                "client library. Credentials are never passed on the command line, because "
                "process listings and shell history are visible to other users.",
            ],
        ),
        (
            "4. Rotation",
            [
                "4.1 Rotation schedule. Every credential must be rotated at least every 90 days. "
                "A credential must also be rotated immediately when an engineer who had access "
                "to it leaves the company or moves to a team that no longer needs it. Manual "
                "rotation outside the automated schedule requires an approved Security ticket "
                "that references the credential ID.",
                "4.2 Automation. Scheduled rotations run through the rotation service. Owners "
                "are notified 14 days before a credential expires and again on the due date. A "
                "rotation completed after its due date is recorded as late and reviewed in the "
                "monthly security report.",
                "4.3 Compromise. A credential suspected of exposure is revoked first and rotated "
                "second, and the Incident Response Plan is started. Revocation must not wait "
                "for a replacement to be ready.",
                "4.4 Overlap. Consumers that cache connections need an overlap window in which "
                "the old and new versions are both valid. The Secrets Rotation Runbook lists "
                "the windows per cluster.",
            ],
        ),
        (
            "5. Access and offboarding",
            [
                "People Operations notifies Security of every departure and internal transfer "
                "on the day it is confirmed. Security then lists the credentials the person "
                "could read and opens rotation tickets for each one, which section 4.1 requires "
                "to be completed immediately.",
                "Quarterly access reviews remove readers who no longer need a credential. "
                "Access that a manager does not confirm within 10 business days is removed "
                "automatically.",
            ],
        ),
        (
            "6. Exceptions",
            [
                "Exceptions are granted by the CISO for at most 30 days and are recorded in the "
                "Security exceptions register with a named owner and an end date. An exception "
                "cannot be renewed more than once.",
            ],
        ),
        (
            "7. Enforcement and reporting",
            [
                "The monthly security report lists late rotations by cluster, credentials "
                "older than 90 days, and open exceptions. Teams with repeated late rotations "
                "present a remediation plan at the next operations review.",
                "Violations of this policy may lead to disciplinary action.",
            ],
        ),
        (
            "8. Revision history",
            [
                "v3.2 (2026-04-01): immediate rotation on transfer as well as departure; overlap "
                "windows moved to the runbook.",
                "v3.1 (2025-10-15): approved Security ticket required for manual rotation.",
                "v3.0 (2025-03-01): rotation period shortened from 180 to 90 days.",
            ],
        ),
    ]
    return sections, {3, 4, 6}


def rotation_runbook(rng: random.Random) -> Layout:
    cluster_notes = {
        "payments": (
            "Payments consumers cache database connections for up to 30 minutes, so the "
            "overlap window is 90 minutes, not the default 15. Check the change freeze "
            "calendar and page the Payments on-call engineer before starting. Rotate the "
            "ledger database credential last, after the gateway and settlement services have "
            "picked up their new versions. Most late rotations in recent quarters came from "
            "this cluster, usually because the freeze window and the due date overlapped."
        ),
        "identity": (
            "Identity signing keys are rotated by publishing the new key first and switching "
            "signing one day later, so that tokens issued with the old key stay verifiable "
            "until they expire."
        ),
    }
    sections: Sections = [
        (
            "When to use this runbook",
            [
                "Use it for scheduled rotations that the rotation service could not complete "
                "automatically, and for immediate rotations after an engineer with access "
                "leaves. Open or link the approved Security ticket first: section 4.1 of the "
                "Credential Management Policy requires one for every manual rotation.",
            ],
        ),
        (
            "Prerequisites",
            [
                "Write access to the credential in the secrets manager, read access to the "
                "service ownership catalog, and the ability to restart the consuming services "
                "or trigger their configuration reload.",
                "Confirm that no deploy is in progress for any consumer.",
            ],
        ),
        (
            "Standard procedure",
            [
                "1. Find the credential ID and its consumers in the service ownership catalog.",
                "2. Create the new version in the secrets manager and keep the old version active.",
                "3. Roll the consumers one at a time and watch error rates for five minutes "
                "after each.",
                "4. Revoke the old version only when no consumer has used it for the cluster's "
                "overlap window.",
                "5. Record the rotation on the ticket, with the time each consumer switched, "
                "and close it.",
            ],
        ),
    ]
    for cluster, (team, services) in CLUSTERS.items():
        note = cluster_notes.get(
            cluster,
            f"Consumers reload credentials within {rng.choice([5, 10, 15])} minutes, so the "
            "default 15-minute overlap window is enough.",
        )
        sections.append(
            (
                f"Cluster notes: {team}",
                [f"Covers {services}. Owned by the {team} team.", note],
            )
        )
    sections += [
        (
            "Verification",
            [
                "Check that every consumer reports the new version ID in its health endpoint "
                "and that the secrets manager shows no reads of the old version.",
            ],
        ),
        (
            "Rollback",
            [
                "If error rates rise, point consumers back to the previous version, which stays "
                "active until step 4. If the old version was already revoked, treat the "
                "rotation as an incident and follow the Incident Response Plan.",
            ],
        ),
    ]
    # Pages: intro | procedure | payments + identity | other clusters | wrap-up.
    return sections, {2, 3, 5, 8}


def incident_response_plan(rng: random.Random) -> Layout:
    severities = [
        (
            "SEV1",
            "customer data exposed, payments unavailable, or a credential confirmed compromised",
            "within 15 minutes, around the clock",
        ),
        (
            "SEV2",
            "a single service degraded with a workaround, or a suspected credential exposure",
            "within 30 minutes during business hours, 60 minutes otherwise",
        ),
        ("SEV3", "no customer impact", "next business day"),
    ]
    roles = [
        ("Incident commander", "owns decisions and the timeline; does not debug."),
        ("Scribe", "keeps the incident log with timestamps for every action and decision."),
        ("Communications lead", "writes internal updates every 30 minutes and customer notices."),
        ("Subject matter experts", "investigate and fix, and report to the commander."),
    ]
    phases = [
        ("Detect", "Alerts, customer reports or audit findings open an incident ticket."),
        (
            "Contain",
            "Stop the damage first: revoke exposed credentials, block traffic, disable features.",
        ),
        ("Eradicate", "Remove the cause: patch, rotate, rebuild affected hosts."),
        ("Recover", "Restore service gradually and watch for recurrence."),
        ("Review", "A blameless postmortem within five business days for SEV1 and SEV2."),
    ]
    sections: Sections = [
        (
            "Purpose",
            [
                "This plan describes how Northwind detects, handles and learns from security "
                "and reliability incidents.",
            ],
        ),
        (
            "Severity levels",
            [f"{name}: {what}. Response {when}." for name, what, when in severities],
        ),
        ("Roles", [f"{role}: {duty}" for role, duty in roles]),
        ("Phases", [f"{phase}. {text}" for phase, text in phases]),
        (
            "Communication",
            [
                "Legal and communications are involved within 30 minutes of any SEV1. "
                "Regulators are notified within 72 hours where personal data is affected.",
                f"Escalation contacts were last confirmed on "
                f"{_day(rng, 2026, 6, 60)}; the next review is due in six months.",
            ],
        ),
    ]
    return sections, {2, 3, 4}


def payments_architecture(rng: random.Random) -> Layout:
    services = [
        ("payments-gateway", "accepts payment requests from checkout and partner APIs"),
        ("ledger", "records every movement of money as double-entry journal lines"),
        ("settlement", "batches captured payments and sends them to acquiring banks nightly"),
        ("fraud-scoring", "scores each payment before authorisation"),
        ("payouts", "pays merchants on their configured schedule"),
    ]
    sections: Sections = [
        (
            "Overview",
            [
                "The Payments cluster runs in two regions, active-active for the stateless "
                "services and active-passive for the ledger database, which is replicated "
                "synchronously.",
                f"Peak load last quarter was {rng.randrange(1800, 2600)} requests per second; "
                f"p99 authorisation latency was {rng.randrange(180, 320)} ms.",
            ],
        ),
        (
            "Services",
            [
                f"{name} {what}. It runs {rng.randrange(4, 13)} replicas per region."
                for name, what in services
            ],
        ),
        (
            "Data stores",
            [
                "The ledger database is the only stateful component. Writes go to the primary "
                "region; the secondary region takes over within five minutes on failover.",
                "Settlement files are kept for seven years in write-once object storage.",
            ],
        ),
        (
            "Credentials",
            [
                "Each service reads its database and partner API credentials from the secrets "
                "manager at start-up and caches connections for up to 30 minutes. This is why "
                "rotations in this cluster need a 90-minute overlap window.",
                "Partner API keys are scoped per acquiring bank, so a leaked key affects one "
                "partner only.",
            ],
        ),
        (
            "Failure modes",
            [
                "A ledger failover pauses new authorisations for up to five minutes. A "
                "rotation without an overlap window drops cached connections and raises "
                "latency until consumers reconnect, as happened in the August incident.",
            ],
        ),
    ]
    return sections, {1, 2, 4}


def on_call_handbook(rng: random.Random) -> Layout:
    sections: Sections = [
        (
            "Expectations",
            [
                "Acknowledge pages within 5 minutes and start working on them within 15. "
                "Rotations are one week long, Monday to Monday, with a secondary on-call "
                "engineer as backup.",
                "If you cannot respond, hand the pager to the secondary and tell the incident "
                "channel.",
            ],
        ),
    ]
    sections.append(
        (
            "Escalation by team",
            [
                f"{team}: covers {services}. Escalate to the team lead after "
                f"{rng.choice([15, 20, 30])} minutes without progress."
                for team, services in CLUSTERS.values()
            ],
        )
    )
    sections.append(
        (
            "Handover and wellbeing",
            [
                "Hand over open incidents and noisy alerts at the end of the shift in the "
                "handover document.",
                "On-call engineers get a day off after any night with more than two pages, and "
                "are paid an on-call allowance per week.",
            ],
        )
    )
    return sections, {1, 2}


def employee_handbook() -> Layout:
    sections: Sections = [
        (
            "Welcome",
            [
                "This handbook covers working hours, time off, benefits and how to get help. "
                "Questions go to the People team through the service desk.",
                "Northwind values clear writing, careful handling of customer data, and "
                "decisions made close to the work.",
            ],
        ),
        (
            "Working hours and time off",
            [
                "Core hours are 10:00 to 15:00 in your local time zone. Everyone has 25 days of "
                "paid holiday plus public holidays, and up to 10 paid sick days a year without "
                "a doctor's note.",
            ],
        ),
        (
            "Benefits",
            [
                "Health, dental and vision insurance from your first day; a learning budget of "
                "$1,500 a year; and a home-office allowance when you join.",
            ],
        ),
        (
            "Equipment and security basics",
            [
                "Your laptop is managed by IT. Keep it updated, never share your accounts, and "
                "report lost devices within 24 hours. Complete security awareness training in "
                "your first week.",
            ],
        ),
        (
            "Leaving Northwind",
            [
                "Return equipment on your last day. Your access is removed that evening, and "
                "Security rotates any shared credentials you could read.",
            ],
        ),
    ]
    return sections, {1, 2, 3, 4}


def pentest_findings(rng: random.Random, leaked_key: str) -> Layout:
    mediums = [
        "verbose error messages on the partner API reveal framework versions",
        "session cookies on the admin console lack the SameSite attribute",
        "the settlement file bucket allows listing by any authenticated internal user",
        "rate limiting is missing on the password reset endpoint",
        "TLS 1.0 is still accepted on a legacy webhook receiver",
    ]
    sections: Sections = [
        (
            "Summary",
            [
                "An external firm assessed internet-facing services and the Payments cluster "
                f"between {_day(rng, 2026, 8, 10)} and {_day(rng, 2026, 8, 20)}. They found 2 "
                "high and 5 medium findings. Both high findings are in the Payments cluster.",
            ],
        ),
        (
            "Scope",
            [
                "In scope: payments-gateway, partner API, admin console, webhook receivers. Out "
                "of scope: corporate IT and third-party SaaS.",
            ],
        ),
        (
            "Finding H-1: hard-coded API key",
            [
                f"A live-format API key, {leaked_key}, was found in a configuration file of the "
                "payments-gateway service. It has been revoked and rotated, and the file removed "
                "from the repository history.",
            ],
        ),
        (
            "Finding H-2: stale service token",
            [
                "A service token belonging to a departed engineer was still valid 41 days after "
                "their exit, contrary to section 4.1 of the Credential Management Policy.",
            ],
        ),
        (
            "Medium findings",
            [f"M-{i}: {finding}." for i, finding in enumerate(mediums, 1)],
        ),
        (
            "Retest plan",
            [
                "High findings are retested within 30 days, medium findings within 90 days. "
                "The Security team owns tracking; each finding has a named engineering owner.",
            ],
        ),
    ]
    return sections, {2, 4, 5}


def budget_variance(rng: random.Random) -> Layout:
    lines = []
    for department in ["Engineering", "Security", "HR", "Finance"]:
        plan = rng.randrange(800, 4000) * 1000
        actual = plan + rng.randrange(-150, 400) * 1000
        pct = (actual - plan) / plan * 100
        lines.append(
            f"{department}: plan ${plan:,}, actual ${actual:,}, variance {pct:+.1f} percent."
        )
    sections: Sections = [
        (
            "Summary",
            [
                "Q3 operating spend was above plan, mostly from cloud infrastructure and "
                "contractor costs. Revenue was in line with the forecast.",
            ],
        ),
        ("Variance by department", lines),
        (
            "Drivers",
            [
                "Cloud spend rose with payments volume and with unused staging capacity. "
                "Contractor costs rose because two Payments hires started later than planned.",
            ],
        ),
        (
            "Actions",
            [
                "Remove unused staging capacity by the end of Q4, and move contractor work to "
                "the new hires once onboarded.",
            ],
        ),
    ]
    return sections, {1, 2}


def _day(rng: random.Random, year: int, month: int, span_days: int) -> str:
    return (date(year, month, 1) + timedelta(days=rng.randrange(span_days))).isoformat()
