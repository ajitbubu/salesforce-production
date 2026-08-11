"""
Salesforce API Client wrapper
"""

import json
import shutil
import subprocess

from simple_salesforce import Salesforce
from .logger import setup_logger

logger = setup_logger(__name__)

class SalesforceClient:
    """Wrapper for Salesforce API operations"""

    def __init__(self, username=None, password=None, security_token=None,
                 instance_url=None, session_id=None, api_version=None):
        """
        Initialize Salesforce client.

        Two auth modes:
          - session_id + instance_url: reuse an existing OAuth session
            (e.g. from the sf CLI — see from_cli())
          - username + password + security_token: SOAP login
            (requires "Allow SOAP API login()" enabled in the org)

        Args:
            username: Salesforce username
            password: Salesforce password
            security_token: Salesforce security token
            instance_url: Salesforce instance URL
            session_id: Existing OAuth access token (skips SOAP login)
            api_version: API version to use, e.g. '67.0'
        """
        self.username = username
        self.instance_url = instance_url
        self.client = None

        extra = {'version': api_version} if api_version else {}

        try:
            logger.info(f"Connecting to Salesforce: {instance_url}")

            if session_id:
                self.client = Salesforce(
                    session_id=session_id,
                    instance_url=instance_url,
                    **extra
                )
            else:
                # simple-salesforce authenticates via username/password/security_token
                # plus a login domain (the instance URL minus ".salesforce.com")
                domain = instance_url.replace('https://', '').replace('.salesforce.com', '')

                self.client = Salesforce(
                    username=username,
                    password=password,
                    security_token=security_token,
                    domain=domain,
                    client_id='SalesforceConsentCreator',
                    **extra
                )

            logger.info("✓ Successfully authenticated to Salesforce")

        except Exception as e:
            logger.error(f"✗ Failed to authenticate to Salesforce: {str(e)}")
            raise

    @classmethod
    def from_cli(cls, org_alias='MyOrg'):
        """
        Build a client from an existing `sf` CLI login (browser OAuth).

        Works even when the org blocks SOAP API login. Requires a prior
        `sf org login web --alias <org_alias> ...`.

        Args:
            org_alias: The sf CLI org alias to reuse

        Returns:
            Authenticated SalesforceClient
        """
        if not shutil.which('sf'):
            raise RuntimeError("Salesforce CLI ('sf') not found on PATH")

        result = subprocess.run(
            ['sf', 'org', 'display', '--target-org', org_alias, '--json'],
            capture_output=True, text=True
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"sf CLI has no authenticated org '{org_alias}'. "
                f"Run: sf org login web --alias {org_alias} --instance-url <your-org-url>"
            )

        info = json.loads(result.stdout)['result']

        # Recent CLI versions hide the token in `org display`; fetch it explicitly
        token_result = subprocess.run(
            ['sf', 'org', 'auth', 'show-access-token', '--target-org', org_alias, '--json'],
            capture_output=True, text=True
        )
        if token_result.returncode != 0:
            raise RuntimeError(f"Could not get access token for org '{org_alias}'")
        access_token = json.loads(token_result.stdout)['result']['accessToken']

        client = cls(
            session_id=access_token,
            instance_url=info['instanceUrl'],
            api_version=info.get('apiVersion'),
        )
        client.username = info.get('username')
        return client

    def query(self, soql_query):
        """
        Execute SOQL query

        Args:
            soql_query: SOQL query string

        Returns:
            Query results
        """
        try:
            logger.debug(f"Executing SOQL: {soql_query}")
            result = self.client.query(soql_query)
            logger.debug(f"Query returned {len(result.get('records', []))} records")
            return result

        except Exception as e:
            logger.error(f"✗ Query failed: {str(e)}")
            raise

    def query_all(self, soql_query):
        """
        Execute SOQL query, following pagination for large result sets.

        Unlike query(), this follows nextRecordsUrl so results are not
        capped at the first page (~2000 records).

        Args:
            soql_query: SOQL query string

        Returns:
            Query results with all records
        """
        try:
            logger.debug(f"Executing SOQL (all pages): {soql_query}")
            result = self.client.query_all(soql_query)
            logger.debug(f"Query returned {len(result.get('records', []))} records")
            return result

        except Exception as e:
            logger.error(f"✗ Query failed: {str(e)}")
            raise

    def create_record(self, sobject_name, data):
        """
        Create a record of any Salesforce object type.

        Args:
            sobject_name: API name of the object, e.g. 'Contact'
            data: Dictionary of field values

        Returns:
            Created record ID
        """
        try:
            logger.debug(f"Creating {sobject_name}: {data}")
            result = getattr(self.client, sobject_name).create(data)

            if not result.get('success'):
                raise Exception(f"Creation failed: {result.get('errors')}")

            return result['id']

        except Exception as e:
            logger.error(f"✗ Failed to create {sobject_name}: {str(e)}")
            raise

    def update_record(self, sobject_name, record_id, data):
        """
        Update a record of any Salesforce object type.

        Args:
            sobject_name: API name of the object, e.g. 'Contact'
            record_id: ID of the record to update
            data: Dictionary of field values to change
        """
        try:
            logger.debug(f"Updating {sobject_name} {record_id}: {data}")
            getattr(self.client, sobject_name).update(record_id, data)

        except Exception as e:
            logger.error(f"✗ Failed to update {sobject_name} {record_id}: {str(e)}")
            raise

    def create_contact_point_email(self, email_data):
        """
        Create ContactPointEmail record

        Args:
            email_data: Dictionary with email data

        Returns:
            Created record ID
        """
        return self.create_record('ContactPointEmail', email_data)

    def create_contact_point_consent(self, consent_data):
        """
        Create ContactPointConsent record

        Args:
            consent_data: Dictionary with consent data

        Returns:
            Created record ID
        """
        return self.create_record('ContactPointConsent', consent_data)
