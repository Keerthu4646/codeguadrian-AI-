"""Configuration loader (Appendix B keys). Values come from env / Key Vault, never code."""
import os

KEYS = [
    'AOAI_ENDPOINT', 'CHAT_DEPLOYMENT', 'EMBED_DEPLOYMENT',
    'SEARCH_ENDPOINT', 'SEARCH_INDEX', 'COSMOS_ENDPOINT', 'COSMOS_DB',
    'BLOB_ACCOUNT_URL', 'REPORT_CONTAINER', 'KEYVAULT_URL',
    'REPO_MCP_URL', 'ANALYSIS_MCP_URL', 'GITHUB_MCP_URL',
    'SCANNER_A2A_URL', 'VALIDATOR_A2A_URL', 'REPORT_A2A_URL',
    'REPORT_VALIDATOR_A2A_URL', 'PRGATE_A2A_URL',
    'FOUNDRY_PROJECT_ENDPOINT', 'FOUNDRY_AGENT_ID',
]
LIMITS = {'MAX_FILES': 200, 'MAX_TOKENS_PER_FILE': 4000, 'SCAN_TIMEOUT_SECONDS': 600}


def get(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key, default)


def limit(key: str) -> int:
    return int(os.environ.get(key, LIMITS[key]))
