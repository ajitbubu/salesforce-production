"""
Pull consent data from Salesforce and save it locally.

Usage:
    python production/pull_consents.py                      # pull ALL consents
    python production/pull_consents.py alice@example.com    # pull one person's consents
    python production/pull_consents.py --org OtherOrg       # different sf CLI org alias

Uses the sf CLI OAuth session (sf org login web --alias MyOrg).
Output is written to exports/<timestamp>-consents.json (inside this folder).
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

# Self-contained: import from the utils/ package next to this script
PRODUCTION_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PRODUCTION_DIR))

from utils.salesforce_client import SalesforceClient
from utils.logger import setup_logger

logger = setup_logger(__name__)

EXPORT_DIR = PRODUCTION_DIR / 'exports'

CONSENT_FIELDS = (
    "Id, Name, PrivacyConsentStatus, EffectiveFrom, EffectiveTo, "
    "DataUsePurpose.Name, ContactPointId, CreatedDate"
)

ALL_CONSENTS_QUERY = f"""
    SELECT {CONSENT_FIELDS},
           TYPEOF ContactPoint WHEN ContactPointEmail THEN EmailAddress END
    FROM ContactPointConsent
    ORDER BY CreatedDate
"""


def escape_soql(value):
    """Escape a string literal for safe interpolation into SOQL."""
    return value.replace('\\', '\\\\').replace("'", "\\'")


def pull_consents(client, email=None):
    """
    Pull consent records, optionally filtered to one person by email.

    The ContactPoint field is polymorphic and can't be filtered directly,
    so per-person lookups resolve the ContactPointEmail id(s) first.
    """
    if not email:
        return client.query_all(ALL_CONSENTS_QUERY)['records']

    safe_email = escape_soql(email)
    cps = client.query_all(
        f"SELECT Id FROM ContactPointEmail WHERE EmailAddress = '{safe_email}'"
    )['records']

    if not cps:
        logger.warning(f"No ContactPointEmail found for {email}")
        return []

    ids = ", ".join(f"'{r['Id']}'" for r in cps)
    return client.query_all(
        f"SELECT {CONSENT_FIELDS} "
        f"FROM ContactPointConsent "
        f"WHERE ContactPointId IN ({ids}) "
        f"ORDER BY CreatedDate"
    )['records']


def clean_record(record):
    """Strip simple-salesforce 'attributes' metadata from a record, recursively."""
    if isinstance(record, dict):
        return {k: clean_record(v) for k, v in record.items() if k != 'attributes'}
    if isinstance(record, list):
        return [clean_record(v) for v in record]
    return record


def main():
    parser = argparse.ArgumentParser(description='Pull consent data from Salesforce')
    parser.add_argument('email', nargs='?', default=None,
                        help='Email address to filter by (omit to pull all consents)')
    parser.add_argument('--org', default='MyOrg',
                        help='sf CLI org alias (default: MyOrg)')
    parser.add_argument('--auth', choices=['cli', 'env'], default='cli',
                        help="Auth mode: 'cli' reuses the sf CLI OAuth session; "
                             "'env' logs in directly via the API using "
                             "SALESFORCE_* credentials from .env (no CLI needed)")
    parser.add_argument('--out', default=None,
                        help='Output file path (default: data/exports/<timestamp>-consents.json)')
    args = parser.parse_args()

    if args.auth == 'env':
        load_dotenv(PRODUCTION_DIR / '.env')
        missing = [v for v in ('SALESFORCE_USERNAME', 'SALESFORCE_PASSWORD',
                               'SALESFORCE_SECURITY_TOKEN', 'SALESFORCE_INSTANCE_URL')
                   if not os.getenv(v)]
        if missing:
            parser.error(f"--auth env requires {', '.join(missing)} in .env or the environment")
        client = SalesforceClient(
            username=os.getenv('SALESFORCE_USERNAME'),
            password=os.getenv('SALESFORCE_PASSWORD'),
            security_token=os.getenv('SALESFORCE_SECURITY_TOKEN'),
            instance_url=os.getenv('SALESFORCE_INSTANCE_URL'),
        )
    else:
        client = SalesforceClient.from_cli(org_alias=args.org)
    records = [clean_record(r) for r in pull_consents(client, args.email)]

    if args.out:
        out_path = Path(args.out)
    else:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
        # Emails can contain path characters ('/', '..'); keep the filename flat
        suffix = (re.sub(r'[^A-Za-z0-9._-]', '_', args.email.replace('@', '_at_'))
                  if args.email else 'all')
        out_path = EXPORT_DIR / f'{stamp}-consents-{suffix}.json'

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, 'w') as f:
        json.dump(records, f, indent=2, default=str)

    logger.info(f"✓ Saved {len(records)} consent record(s) to {out_path}")


if __name__ == '__main__':
    main()
