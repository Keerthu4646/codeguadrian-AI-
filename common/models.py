"""Shared Finding schema (Section 4.2)."""
from enum import Enum
from pydantic import BaseModel, Field


class Category(str, Enum):
    VULNERABILITY = 'vulnerability'
    BUG = 'bug'
    CODE_SMELL = 'code_smell'
    ERROR = 'error'


class Severity(str, Enum):
    CRITICAL = 'critical'
    MAJOR = 'major'
    MINOR = 'minor'
    INFO = 'info'


class Finding(BaseModel):
    id: str
    category: Category
    severity: Severity
    title: str
    file_path: str
    start_line: int
    end_line: int
    evidence: str = Field(description='Exact code snippet from the repo')
    explanation: str
    rule_id: str | None = None      # e.g. Semgrep or Bandit rule
    cwe: str | None = None          # e.g. CWE-89
    owasp: str | None = None        # e.g. A03:2021 Injection
    suggested_fix: str
    confidence: float = 0.0         # set by Code Validation Agent
    validated: bool = False
