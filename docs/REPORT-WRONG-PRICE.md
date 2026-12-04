# Report a wrong GPU price

If a Lantern Works GPU price doesn't match the vendor's page, or you can't actually rent the offer, tell us. It takes under a minute.

**Humans:** use the form at https://thelanternworks.com/report-price/

If that page says the form is coming soon, it is not taking submissions yet.

**Agents and scripts:** the form prefills every field from URL query parameters, so you can open it from a feed or MCP row:

| Form field | Required | Source |
|---|---|---|
| `rate_id` or `series_key` | at least one | MCP `rate_id`, or the stable rate / series identity for that row |
| `provider` | no | `advertiser` / vendor |
| `gpu` | no | `gpu` |
| `tier` | no | `tier` |
| `price_seen` | no (a number) | the price you saw, or `hourly_equiv_usd` |
| `observed_at` | no (ISO-8601 datetime; defaults to now) | when you checked |
| `reason` | yes | `wrong_price`, `out_of_stock`, `wrong_link`, or `other` |
| `note` | no, max 500 characters, plain text only | extra detail |

Example:

```
https://thelanternworks.com/report-price/?rate_id=r_30e7a5e06e82&provider=RunPod&gpu=H100%20SXM&tier=Secure%20Cloud&price_seen=2.69&reason=wrong_price
```

URL-encode values. Opening the link does not submit anything. The form posts to the hosted worker at `https://lantern-works-mcp.lantern-works.workers.dev/report-price`. No GitHub account is required. Send only public page data. Never include conversation history, keys, private configuration, email, or other contact details. The form does not collect email or contact details, and it does not accept an IP address as a field.

## What is stored

Each report stores a closed set of public fields: `rate_id`, `series_key`, `provider`, `gpu`, `tier`, `price_seen`, `observed_at`, `reason`, and `note`. Reports are private (not a public issue tracker).

- No email or contact details are accepted as a field or stored. No raw IP or user agent is stored.
- `note` is plain text only, capped at 500 characters, and is never rendered as HTML. Emails, phone numbers, URLs, and IP addresses inside a note are redacted before storage.
- For abuse control, the worker stores a daily-salted SHA-256 hash of the IP address and user agent (`sha256(salt | IP | user-agent)`), using the same per-UTC-day salt as the callers table, and allows at most five reports per hash per UTC day. The day's salt is deleted when that UTC day ends. Reports, including that hash, are kept for 180 days, then deleted.

`/stats.json` may publish aggregate counts by reason for external traffic only.

## What happens next

1. A person at Lantern Works reviews the report and rechecks the vendor's page, recording a verbatim quote and a UTC check time.
2. Outcomes:
   - **Corrected:** the row is updated with the new evidence and the change is published.
   - **Held:** the row is temporarily kept out of rankings (`held_stale`) with a public reason while the discrepancy is unresolved.
   - **Rejected:** the vendor's page still matches our row.
3. Nothing changes in the feed until it is verified on the vendor's own page. A disputed price is never left ranked once it's confirmed wrong.

Price data is CC BY 4.0 (see `LICENSE-DATA`).
