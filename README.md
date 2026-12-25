# monobank-mcp

MCP server for the [monobank personal API](https://api.monobank.ua/docs/index.html), built with FastMCP.

## Run

1. Get a personal token at https://api.monobank.ua/.
2. Clone this repo and, inside it, create `.env` (ignored by git) with that token and a random bearer token that MCP
   clients will use to access this server:

   ```sh
   echo "MONOBANK_TOKEN=your-token" > .env
   echo "MCP_TOKEN=$(openssl rand -hex 32)" >> .env
   ```

   Exported variables work too.
3. Start the server:

   ```sh
   docker compose up -d --build
   ```

The MCP endpoint is `http://localhost:8000/mcp` (streamable HTTP). Clients must send the header
`Authorization: Bearer <MCP_TOKEN>`. To add it to Claude Code:

```sh
claude mcp add --transport http monobank http://localhost:8000/mcp \
  --header "Authorization: Bearer <MCP_TOKEN>"
```

## Tools

| Tool | What it does |
|---|---|
| `get_client_info` | Name, accounts, jars, balances (once per 60 s) |
| `get_statement` | Transactions for up to 31 days (once per 60 s) |
| `get_currency_rates` | Exchange rates |
| `get_bank_public_key` | Bank public key and server time |
| `set_webhook` | Set or disable the transaction webhook |
| `create_payment` | Create a payment, which you confirm in the monobank app |
| `get_payment_status` | Payment status |
| `cancel_payment` | Cancel an unconfirmed payment |

Payment tools return 403 until you enable payments for the token at https://api.monobank.ua/.

## Security

Anyone with `MCP_TOKEN` can read your account data, so keep it secret. To replace it, change `.env` and run
`docker compose up -d` again. The server speaks plain HTTP and Compose publishes it on localhost only; put it behind
an HTTPS proxy before exposing it. The server rejects unknown host names with a 421 error, so also add the proxy's
public host name under `environment` in `docker-compose.yml`:

```yaml
FASTMCP_HTTP_ALLOWED_HOSTS: '["mcp.example.com"]'
```

Keep your MCP client's confirmation prompt on for `set_webhook` (it can send
all new transactions to another address) and `create_payment`.

## Test

```sh
uv run python tests/test_server.py
```
