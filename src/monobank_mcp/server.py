import secrets

from fastmcp import FastMCP
from fastmcp.server.auth import AccessToken, TokenVerifier

from monobank_mcp.config import MCP_TOKEN
from monobank_mcp.tools import accounts, documents, payments


class EnvTokenVerifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        if secrets.compare_digest(token.encode(), MCP_TOKEN.encode()):
            return AccessToken(token=token, client_id="owner", scopes=[])
        return None


mcp = FastMCP(
    "monobank",
    auth=EnvTokenVerifier(),
    instructions=(
        "Access to the user's monobank account. All money amounts are integers in minor "
        "units (kopiykas, cents). Currencies are numeric ISO 4217 codes (980 UAH, 840 USD, "
        "978 EUR). Times in responses are Unix seconds. get_client_info and get_statement "
        "are each limited to one call per 60 seconds: reuse earlier results, and wait "
        "before retrying on a 429 error. For questions about the bank's rules, fees, limits or "
        "interest rates, do not answer from memory: use search_documents and cite the document, "
        "page and in_force_from date."
    ),
)
for router in (accounts.router, payments.router, documents.router):
    mcp.mount(router)


def main() -> None:
    # The container binds 0.0.0.0, which turns FastMCP's DNS rebinding guard off by default.
    mcp.run(transport="http", host="0.0.0.0", port=8000, stateless_http=True, host_origin_protection=True)
