# Non-KOT Leak Detector

A tiny, zero-dependency Python 3 prototype that runs a **nightly operational reconciliation** for an Indian restaurant and prints a plain-English **Owner Exception Digest**.

It is built to catch **non-KOT cash leakage**: food that left the kitchen, guests who were served, and cash that was collected, even when no POS bill was ever created.

All datasets in `data/` are **100% synthetic**. Names, bills, weights, and cash figures are invented for this demo.

## The loophole

On cash tables, takeaway/parcel orders, and late-night shifts, a common leak looks like this:

1. A guest orders food.
2. Staff skip punching the order into the POS, so no Kitchen Order Ticket (KOT) is printed.
3. The kitchen still cooks the dish from a verbal order.
4. The guest is served, or the parcel is packed.
5. Cash is collected directly and pocketed.

Because no bill exists, an audit of POS bills finds nothing. The food still moved, the guest still sat at the table, a parcel container still left the counter, and the cash drawer still fails to match. The fix is to reconcile those physical and operational trails every night.

## Nine controls that close the loophole

1. **KOT prints in the kitchen.** No KOT, no food. Only a manager can delete a KOT.
2. **Daily weight-based issue of key ingredients**, matched to recipe-wise billing.
3. **Count parcel containers like cash** against parcel and delivery-app orders.
4. **Table-wise UPI QR linked to the exact bill amount.**
5. **Covers vs. bills per captain and shift.**
6. **Cash only at the counter**, never at the table.
7. **CCTV on the kitchen pass, billing counter, and parcel counter.**
8. **Occasional mystery cash customers.**
9. **Rotate captains and compare numbers.**

This prototype automates the nightly cross-checks behind controls 1, 2, 3, 5, and 6.

## What the detector checks

| Check | What it compares | What a leak looks like |
| --- | --- | --- |
| Ingredient vs. recipe consumption | Kitchen issue weight of paneer, chicken, butter, and cooking oil vs. theoretical grams from billed dishes, inside a waste band | Extra kilos with no matching bills, converted to unbilled plates and a ₹ gap |
| Parcel container control | Containers issued vs. billed parcel + delivery-app orders | Containers that left the counter with no bill |
| Covers vs. bills and captain outliers | Guest covers vs. bills per captain and shift; bill-per-cover and cash-to-UPI share vs. shift peers | One captain with many covers, thin billed revenue, and a cash-heavy mix |
| KOT deletions and cash close | Deleted/voided KOTs and manager approval; expected cash (`billed sales − UPI/card/delivery-app settlements`) vs. cash handed over | An unapproved deletion, and a cash-counter shortfall |

## Where AI agents fit

An agent does not need to "read the books" like a person. A practical nightly loop is:

1. Pull exports from the web-based POS, inventory sheet, parcel log, cover sheet, KOT log, and payment dashboard.
2. Run this deterministic reconciliation.
3. Alert the owner only when the digest has exceptions.

Review exceptions, not ledgers — a ₹500 gap caught today never becomes a ₹5 lakh fraud next year.

`--format json` and `--format markdown` exist so the digest can be piped into that alert or agent.

## Quickstart

Python 3 stdlib only. No `pip install`.

```bash
python3 reconcile.py
python3 reconcile.py --data data/clean_night
python3 -m leak_detector --data data/leak_night --format json
python3 -m unittest discover -s tests -v
```

`python3 reconcile.py` defaults to `data/leak_night`. Exit code `0` means all checks are green, `1` means exceptions were found, and `2` means the data folder could not be read.

## Sample output

Busy Saturday night with planted leaks (`data/leak_night`):

```text
NIGHTLY OWNER EXCEPTION DIGEST
Restaurant: Saffron Leaf Kitchen
Date: Saturday, 19 Dec 2026
Source folder: data/leak_night

7 exceptions need your review tonight.
These signals overlap, so do not add the rupee gaps into one loss figure.
Review exceptions, not ledgers.

1. Paneer issued above billed recipes
   Kitchen issued 9.18 kg of paneer, but billed dishes need 7.53 kg (waste band 5%). Using Paneer Butter Masala as the signature dish (180 g per plate), the extra 1.65 kg is equivalent to about 9.2 unbilled plates. Estimated revenue gap ₹2,935.

2. Chicken issued above billed recipes
   Kitchen issued 19.00 kg of chicken, but billed dishes need 17.20 kg (waste band 5%). Using Chicken Tikka as the signature dish (220 g per plate), the extra 1.80 kg is equivalent to about 8.2 unbilled plates. Estimated revenue gap ₹3,113.

3. Butter issued above billed recipes
   Kitchen issued 6.11 kg of butter, but billed dishes need 5.64 kg (waste band 5%). Using Butter Chicken as the signature dish (40 g per plate), the extra 0.47 kg is equivalent to about 11.7 unbilled plates. Estimated revenue gap ₹4,212.

4. Parcel containers issued above billed takeaway and delivery-app orders
   Parcel counter issued 57 containers (1 damaged). POS shows 16 parcel bills and 28 delivery-app orders (44 total). 12 containers have no matching bill. At the average parcel ticket of ₹484, estimated revenue gap ₹5,809.

5. Ramesh is an outlier on the late night shift
   Ramesh raised 8 dine-in bills for ₹6,800. 42 covers served but only 26 covers billed (16 guests with no matching bill); average bill per cover ₹162 vs shift peer average ₹276; cash-to-UPI share 93% vs shift peer average 35%.

6. K5842 deleted without manager approval
   K5842 (Butter Chicken x2) was deleted at 23:41 on the late night shift by captain Ramesh, with no manager approval and no bill. Estimated revenue gap ₹720.

7. Declared cash is short of billed cash sales
   Billed sales ₹91,420 minus UPI, card, and delivery-app settlements ₹57,800 leaves expected cash ₹33,620. Counter declared ₹31,770. Shortfall ₹1,850.

A small gap caught tonight is cheaper than a large fraud next year.
```

Normal night (`data/clean_night`):

```text
NIGHTLY OWNER EXCEPTION DIGEST
Restaurant: Saffron Leaf Kitchen
Date: Saturday, 19 Dec 2026
Source folder: data/clean_night

All checks are green. Kitchen stock, parcel containers, covers,
KOT deletions, and cash close sit inside tonight's tolerances.
No owner action needed.
```

## Synthetic data

Each night folder contains the same export shapes a restaurant can produce without any vendor SDK:

- `config.json` — restaurant name, date, and tolerance bands
- `recipes.csv` — dish, ingredient, grams per plate, price
- `pos_bills.csv` / `pos_items.csv` — billed sales
- `kitchen_issues.csv` — daily ingredient issue by weight
- `parcel_containers.csv` — containers issued and damaged
- `covers.csv` — guest covers by captain and shift
- `kot_log.csv` — printed, deleted, and approved KOTs
- `cash_close.csv` — cash declared at close

`data/leak_night/` plants missing paneer/chicken/butter weight, 12 unbilled parcel containers, late-night captain Ramesh with high covers and low billed revenue, unapproved KOT `K5842`, and a ₹1,850 cash shortfall.

`data/clean_night/` stays inside the waste, container, peer, and cash tolerances, and produces zero alerts.

These files are **100% synthetic**. They do not come from a real restaurant, POS, or payment system.

## Layout

```text
reconcile.py              one-command entry
leak_detector/            loader, four checks, digest renderers
data/leak_night/          planted-leak Saturday
data/clean_night/         all-green Saturday
tests/                    stdlib unittest coverage
```
