Source: https://cwe.mitre.org/data/definitions/78.html
cwe_id: CWE-78
owasp_id: A03:2021
topic: command-injection
language: python
severity_hint: critical
# CWE-78: OS Command Injection
## What it is
OS command injection happens when a program builds a shell command from untrusted input. Shell
metacharacters such as `;`, `&&`, `|` or backticks let an attacker append their own commands.
## Impact
The attacker runs arbitrary commands with the application's permissions: reading files, installing
malware or moving to other systems.
## How to spot it in Python
`os.system(...)`, `os.popen(...)`, and `subprocess.run/call/Popen(..., shell=True)` where the command
string contains a variable, for example `os.system("ping -c 1 " + host)`.
## Fix
Do not use a shell. Pass the program and its arguments as a list: `subprocess.run(["ping", "-c", "1", host], check=True)`.
Validate the input against an allow-list (for example a hostname pattern). An argument list without
`shell=True` is the safe pattern and should not be reported as injection.
