# Rules 7: the monthly bill

A charge is positive, a credit is negative.

## Lines

- **R7.1** A bill has eight lines in this order: pool taken, battery taken, grid bought, losses, pool given, battery
  given, grid sold, fee. All eight are there, even when they are 0.
- **R7.2** The first three and the three credits are the member's Wh of that flow times the price of the slot's band
  (R6.6), added up over the whole month in millicents. Nothing is rounded per slot, day or band.
- **R7.3** The losses line is the member's part of the month's losses in Wh (R5.8) times the loss price.
- **R7.4** The fee is the fee for one third (R6.8) times the member's counted thirds (R2.8).

## Rounding

- **R7.5** Each line of each member is rounded once, to the nearest cent. Exactly half a cent goes in the member's
  favour: a charge of 12.5 cents becomes 12, a credit of 12.5 cents becomes 13.
- **R7.6** The **pool total** of a line is the sum of all members' millicents on it, rounded the same way. The
  members' cents on a line must add up to it. If they do not, the difference is spread in the **cent round**: one cent
  more (or one cent less, if the members' cents add up to too much) for each member in turn, the most beams first,
  equal beams in alphabetical order, until it is used up. Members whose line is exactly 0 millicents are left out.
  (The fee is in whole cents, so it never needs this.)

## Balance and payment

- **R7.7** The balance is what was carried over from the member's last bill plus the eight lines. A new member starts
  with 0.
- **R7.8** A balance of 500 cents or more is **due**, and 0 is carried over. A smaller balance, credits included, is
  not collected or paid out: the bill says 0 due and carries the whole balance over to the next month.
- **R7.9** Two bills are always settled in full, whatever the balance: the December bill and the bill of the month in
  which the member leaves. A negative due is paid to the member. Nothing is carried over.

## The pool's money

- **R7.10** The month's **statement** adds up each line over all bills; every sum equals the pool total of R7.6.
  Carried balances are not part of it.
- **R7.11** The cooperative passes grid bought plus grid sold on to the grid. All other lines go to the **fund**,
  which may lose money in a month. So the lines of all bills equal the grid's part plus the fund's, to the cent.
