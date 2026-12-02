# XAUUSD signal bot and web app

Two parts, both free and both paper-only (no broker connection):

- `index.html`, `manifest.webmanifest`, `sw.js`, `icon-192.png`, `icon-512.png`: a mobile web app that shows signals and a virtual account, and installs on your phone like an app.
- `bot.py` + `.github/workflows/signal.yml`: a bot that GitHub runs every hour and that sends you a Telegram message when a setup appears.

Strategy (1-hour chart): EMA50 above EMA200 for buys, below for sells. Entry when RSI(14) pulls back under 40 (buys) or over 60 (sells) and then crosses back. Stop loss 1.5 x ATR, take profit 2 x the stop distance, 1% risk. Trading window 08:00 to 20:00 UTC, Monday to Friday.

## Setup (works from a phone browser)

### 1. Get a market data key
Sign up at twelvedata.com (free plan). Copy your API key.

### 2. Make a Telegram bot
1. In Telegram, open **@BotFather**, send `/newbot`, follow the prompts, and copy the **bot token**.
2. Open your new bot and send it any message (for example "hi").
3. In your browser open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` (replace `<YOUR_TOKEN>`). Find `"chat":{"id":123456789` and copy that number. That is your **chat id**.

### 3. Create the GitHub repository
1. At github.com, create a new **public** repository (for example `xau-signals`).
2. **Add file > Upload files**: upload all of these: `index.html`, `manifest.webmanifest`, `sw.js`, `icon-192.png`, `icon-512.png` and `bot.py`, then commit.
3. **Add file > Create new file**. In the name box type `.github/workflows/signal.yml` (typing the slashes creates the folders). Paste the contents of `signal.yml` and commit.

### 4. Add your keys as secrets
Repository **Settings > Secrets and variables > Actions > New repository secret**. Add three:

| Name | Value |
|---|---|
| `TWELVE_DATA_KEY` | your Twelve Data key |
| `TELEGRAM_BOT_TOKEN` | the bot token from BotFather |
| `TELEGRAM_CHAT_ID` | the chat id number |

Never put these in the files themselves.

Optional: under the **Variables** tab you can add `ACCOUNT_BALANCE` (default 10000), `RISK_PERCENT` (default 1), `START_HOUR` and `END_HOUR` (UTC, default 8 and 20). These set the suggested lot size and trading window.

### 5. Test it
**Actions** tab > **XAUUSD signal check** > **Run workflow**, tick **Only send a test Telegram message**, run. You should get a Telegram message within a minute. Then run it again with the box unticked to check the full path; "No setup" in the log is normal.

### 6. Publish the web app
**Settings > Pages**: Source **Deploy from a branch**, branch **main**, folder **/ (root)**, save. After a minute your site is at `https://<your-username>.github.io/<repo-name>/`. Open it in Chrome, expand **Settings** in the app, paste your Twelve Data key (it is saved only in your browser) and tap **Save & reload**.

### 7. Install it as an app
On the site in Chrome, tap the **Install** button at the top of the page, or the browser menu (three dots) and **Install app** / **Add to Home screen**. It then opens full screen from its own icon and still opens without internet (prices need a connection). The installed app only checks signals while it is open; the Telegram bot is what alerts you when it is closed.

## Good to know

- The bot runs at five minutes past each hour, Monday to Friday. GitHub sometimes delays scheduled runs by several minutes, and a signal is only sent if the candle closed within the last 90 minutes. Running it manually a second time right after a signal can send the same alert twice.
- GitHub pauses scheduled workflows after 60 days with no activity in the repository. If alerts stop, open the Actions tab and re-enable the workflow.
- All times are UTC. South Africa is UTC+2, so the default window is 10:00 to 22:00 your time.
- Lot sizes assume 1.00 lot = 100 oz of gold, which is standard on most MT5 brokers. Check your broker's contract size.
- Results are not guaranteed. Test on a demo account first. This is not financial advice.
