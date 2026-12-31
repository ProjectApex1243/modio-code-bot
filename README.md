# Monke Roulette bot

- `/stats`: players online now, played today, new today, headsets with the game, accounts. For everybody.
- `/revenue`: what has been sold, an estimate at US prices. Only for the owner of the bot's Discord application, and only they see the answer.

## Settings (on Render: Environment)

| Name | What |
|---|---|
| `DISCORD_TOKEN` | the bot's token from discord.com/developers |
| `SUPABASE_SERVICE_ROLE_KEY` | a secret key of the MonkeRoulette project on Supabase (Project Settings, API Keys). It opens the whole database: never put it in this repository |

New or changed price: `prices.json`, name and US price in cents.

Test: `python test_stats.py`
