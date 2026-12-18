Source: https://owasp.org/Top10/A07_2021-Identification_and_Authentication_Failures/
owasp_id: A07:2021
topic: credentials
language: any
# OWASP Top 10 A07:2021 – Identification and Authentication Failures
Covers weak authentication, including default and hard-coded credentials. Credentials in source code
are exposed to everyone with repository access and are hard to rotate. Store secrets in a vault, use
managed identities where possible, and scan commits for secrets. Related CWEs: CWE-798, CWE-259.
