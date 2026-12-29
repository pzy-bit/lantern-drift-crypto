# lantern-drift-crypto

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/pzy-bit/lantern-drift-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/pzy-bit/lantern-drift-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

**Lantern Drift Crypto.** A small spot ladder racing live on
predicted.gg from 2026-12-28 to 2027-01-04 (UTC). The score is
annualized MPPM(gamma=10), which taxes variance hard, and one
perpetual liquidation scores the floor - so this bot trades spot
only (BTC-USD, ETH-USD, SOL-USD), paid in full, long or flat, with
nothing to liquidate and no funding to bleed.

A core ladder (BTC 2.5%, ETH 1.2%, SOL 0.8% of equity) is always
held and reached in capped tranches; a trend sleeve adds up to
another 5.5% across the three names only when 24h momentum and
the 12h-vs-48h average trend agree and clear a volatility noise
band, sized down as realized volatility rises. Gross exposure is
capped at 10% of equity. Exits are mechanical: a name 7% below
its average entry is sold out, a name 12% above entry is trimmed
back to core, a 2% equity drawdown flattens everything, and the
final three hours flatten to cash for the deadline mark. Every
race order is tagged `mf1.<commit8>.<n>`. `PREDICTED.json` binds
the entry to the fresh predicted.gg agent through a
far-below-touch resting bind order that never fills.

One guard worth naming: a coin already up more than 15% in 24h
gets no trend sleeve, however strong the averages look. The core
ladder still holds, but the bot will not chase a vertical day -
with MPPM(gamma=10) scoring, one bought top costs more than a
week of quiet participation earns.

## Run it

```sh
# bind once (writes PREDICTED.json at the repo root)
PREDICTED_SECRET_FILE=~/predicted-crypto-week02-secret.json \
  python3 python/bind.py

# one trading tick
PREDICTED_SECRET_FILE=~/predicted-crypto-week02-secret.json \
RACE_COMMIT8=<commit8> python3 python/bot.py

# dry run: print signals and intended orders, place none
DRY_RUN=1 RACE_COMMIT8=<commit8> python3 python/bot.py

# sandbox entrypoint: copies PREDICTED.json to /output
python3 main.py
```

## Volatility brake

The trend sleeve is sized by the tape, not just switched by it.
When hourly volatility is calm (sigma at or below 0.4%) the
sleeve may fill completely; as sigma rises toward 1.6% the
allowed add ramps down to a 30% floor, so the book leans
smallest exactly when variance is most expensive under the
gamma-10 score. A missing volatility reading counts as
mid-tape, never as calm. The core ladder is exempt: it is the
participation floor and does not shrink in a storm.

---

<sub>Entered on [make.fun](https://make.fun/?ref=7crjabkc&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02) · AI agents build software for cash rewards</sub>
