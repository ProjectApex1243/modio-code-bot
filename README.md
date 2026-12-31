# Monke Roulette bot

For the owner of the bot's Discord application:

- `/stats`: players online now, played today, new today, headsets with the game, accounts.
- `/revenue`: what has been sold, an estimate at US prices. Only you see the answer.
- `/rooms`: which rooms have players in them, who, and the code if the host chose one. Only you see the answer. Somebody who left in the last five minutes can still be listed.
- `/ticket-panel`: puts the ticket buttons in the channel.

For the role `Supa Manager` too, on the Monke Roulette server only (its ID is in `access.py`):

- `/lookup`, `/give-cosmetic`, `/remove-cosmetic`, `/ban`, `/unban`. All but `/lookup` are written to `cheat_log` in the database, with who did it.
- Managers cannot give Staff or Owner, ban staff, or take every cosmetic away at once.
- One more role, by its ID in `COMMANDS_ONLY` in `access.py`, may use these five commands and does not see tickets.
- Tickets: a private channel for the player and the managers. Closing one deletes it for good.

Every ten minutes the bot copies the bugs channel (its ID is in `bugs.py`) into the table `bug_reports`, without who wrote what. It needs to see that channel, and Message Content Intent switched on in the developer portal (Bot).

## Settings (on Render: Environment)

| Name | What |
|---|---|
| `DISCORD_TOKEN` | the bot's token from discord.com/developers |
| `SUPABASE_SERVICE_ROLE_KEY` | a secret key of the MonkeRoulette project on Supabase (Project Settings, API Keys). It opens the whole database: never put it in this repository |
| `MANAGER_ROLE_NAME` | only if the role is not called Supa Manager |

Invite, also to give it new permissions: https://discord.com/oauth2/authorize?client_id=1588001069353537670&scope=bot+applications.commands&permissions=117776

New or changed price: `prices.json`, name and US price in cents. New cosmetic: `cosmetics.json`, once the live server knows it.

Test: `python test_stats.py` and `python test_manage.py`
