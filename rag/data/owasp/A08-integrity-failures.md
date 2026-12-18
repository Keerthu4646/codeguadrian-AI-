Source: https://owasp.org/Top10/A08_2021-Software_and_Data_Integrity_Failures/
owasp_id: A08:2021
topic: deserialization
language: any
# OWASP Top 10 A08:2021 – Software and Data Integrity Failures
Includes insecure deserialisation: loading objects from data an attacker can modify. In Python, `pickle`
must never be used on untrusted input. Use data-only formats (JSON) with schema validation, or verify
a digital signature before trusting serialized data. Related CWE: CWE-502.
