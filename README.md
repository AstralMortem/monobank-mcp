# monobank-mcp

MCP server for the [monobank personal API](https://api.monobank.ua/docs/index.html), built with FastMCP.

## Run

1. Get a personal token at https://api.monobank.ua/.
2. Clone this repo and create `.env` (ignored by git):

   ```sh
   git clone https://github.com/AstralMortem/monobank-mcp.git
   cd monobank-mcp
   cp .env.example .env
   ```

   Fill in the values listed under [Configuration](#configuration).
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

## Configuration

Set these in `.env` or export them. After a change, run `docker compose up -d` again.

| Variable | Required | Value |
|---|---|---|
| `MONOBANK_TOKEN` | yes | Personal token from https://api.monobank.ua/ |
| `MCP_TOKEN` | yes | Bearer token that MCP clients must send. Generate it with `openssl rand -hex 32` |
| `ALLOWED_HOSTS` | no | Extra host names clients may use, as a JSON list: `["mcp.example.com"]`. `localhost` always works |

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

- Anyone with `MCP_TOKEN` can read your account data and create payment requests, so keep it secret.
- The server speaks plain HTTP and Compose publishes it on localhost only. To expose it, put an HTTPS proxy in front and
  add the proxy's public host name to `ALLOWED_HOSTS`; unknown host names get a 421 error. Do not use `["*"]`, which
  turns that check off.
- Keep your MCP client's confirmation prompt on for `set_webhook` (it can send all new transactions to another address)
  and `create_payment`.

## Test

```sh
uv run python tests/test_server.py
```
