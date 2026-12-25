# Rules 1: units, days and intervals

## Units

- **R1.1** Energy is a whole number of watt-hours (Wh). Money is a whole number of cents.
- **R1.2** Prices are whole cents per kilowatt-hour. Wh times cents per kWh gives thousandths of a cent, called
  **millicents**, which are whole numbers too. Only a charge that is not rounded yet is in millicents.

## Intervals

- **R1.3** A day is cut into intervals of 15 minutes, numbered from 0 in the order they pass. The number is called the
  **slot**.
- **R1.4** A normal day has 96 slots. The last Sunday of March has 92: the clock jumps from 02:00 to 03:00. The last
  Sunday of October has 100: the hour from 02:00 to 03:00 happens twice.
- **R1.5** The clock time at which a slot starts:

  | Day | Slots | Clock time |
  |---|---|---|
  | Normal | 0 to 95 | slot × 15 minutes after 00:00 |
  | Last Sunday of March | 0 to 7 | slot × 15 minutes after 00:00 |
  | | 8 to 91 | (slot + 4) × 15 minutes after 00:00, so slot 8 is 03:00 |
  | Last Sunday of October | 0 to 11 | slot × 15 minutes after 00:00 |
  | | 12 to 99 | (slot − 4) × 15 minutes after 00:00, so slot 12 is 02:00 again |

## Special hours

- **R1.6** Slots 8 to 11 of the last Sunday of March (03:00 to 04:00) are the **bridge hour**.
- **R1.7** Slots 12 to 15 of the last Sunday of October (the second 02:00 to 03:00) are the **gift hour**.
- Both have their own prices: see R6.4 and R6.5.

## Month

- **R1.8** A billing month is a calendar month: all intervals of all its days, in order.
