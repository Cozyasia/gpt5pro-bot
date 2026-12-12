# NEYRONIX website and Telegram Mini App

The static site has separate entry points on the same web host:

- Public website: `https://neyronix-web.onrender.com/`
- Telegram Mini App: `https://neyronix-web.onrender.com/miniapp.html`

The website's **Сайт** link from inside the Mini App opens the public root. Set `MINIAPP_URL` on the Telegram bot service to the Mini App URL above. The bot menu opens that URL. Leave the existing `WEBAPP_URL` and tariff settings unchanged; `MINIAPP_URL` takes precedence for the menu, while payment buttons keep their current tariff/checkout page.

Inside the Mini App, selecting a direction keeps the user on the current screen and displays that direction's functions. Every direction offers two destinations: launch its bot scenario or open the matching website section. The in-app Back button and **← Все направления** return to the Mini App mode cards. Website links carry `from=miniapp`, so the website's **Главная** and return link lead back to those same cards instead of the model catalog.

Set `TARIFF_URL` only if you need to override the existing tariff/checkout page. Billing buttons use that page and its checkout bridge; `MINIAPP_URL` is reserved for the Telegram Mini App.

Deploy the static site first, then set `MINIAPP_URL` and restart the bot service. Startup logs the final menu URL. The separate static site is defined by `render-web-mvp.yaml`.
