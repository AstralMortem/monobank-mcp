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
| `search_documents` | Find the most relevant passages in the bank's official rules and tariffs |
| `read_document` | Read pages of those documents |

Payment tools return 403 until you enable payments for the token at https://api.monobank.ua/.

## Official documents

`search_documents` and `read_document` use the rules and tariffs from https://monobank.ua/documents, in Ukrainian:

| Document | What it covers |
|---|---|
| `terms` | Rules for personal clients |
| `rates` | Fees, limits and interest rates for personal clients |
| `terms-changes` | What changed in the latest version |
| `terms-monobusiness` | Rules for business clients |
| `rates-monobusiness` | Fees for business clients |
| `rates-acquiring` | Fees for accepting payments |

- **Always current:** on every call the server asks the bank which version is in force today, and downloads a document
  only when that version changed. If the bank's website is down, the tools return an error, not a possibly old copy.
- **Stored on disk:** the text and search index are in the `documents` Docker volume, so they survive restarts.
  `docker compose down -v` deletes them, and the next search downloads them again.
- **Short answers:** search returns the 5 best passages with their page and section, not whole pages, to save tokens. It
  matches pieces of words, so Ukrainian endings do not matter, but it does not know synonyms.
- **Known limit:** the version list comes from an undocumented endpoint of the bank's website, so a site update can break
  these two tools.

## Security

- Anyone with `MCP_TOKEN` can read your account data and create payment requests, so keep it secret.
- The server speaks plain HTTP and Compose publishes it on localhost only. To expose it, put an HTTPS proxy in front and
  add the proxy's public host name to `ALLOWED_HOSTS`; unknown host names get a 421 error. Do not use `["*"]`, which
  turns that check off.
- Keep your MCP client's confirmation prompt on for `set_webhook` (it can send all new transactions to another address)
  and `create_payment`.

## Code

| Path in `src/monobank_mcp/` | What is in it |
|---|---|
| `server.py` | Server setup, bearer token check, `main` |
| `config.py` | Environment variables |
| `models.py` | Data models |
| `bank.py` | Client for the monobank API |
| `tools/` | The MCP tools: accounts, payments, documents |
| `documents/` | Version check and download (`store.py`), PDF reading (`pdf.py`), SQLite storage and search (`database.py`) |

## Test

```sh
uv run python tests/test_server.py
```
