# Rules 4: the pool

Each slot is settled on its own, in order. Only members active on that day take part.

## The order of settling a slot

- **R4.1** First the members' surpluses cover the members' needs. The energy shared this way is the smaller of the two
  totals.
- **R4.2** When surplus is left, it goes to the battery as far as R5.2 allows, and the rest is sold to the grid.
- **R4.3** When need is left, the battery covers what R5.5 allows, and the rest is bought from the grid.

## Not enough for everyone: equal parts

- **R4.4** If the needs are larger than the surpluses, the surpluses are handed out in **equal parts**, not in
  proportion to the needs. Take the members with a need, the smallest need first, equal needs in alphabetical order.
  Each gets the smaller of their need and their equal part: the energy still to hand out, divided by the number of
  members not served yet (this one included), rounded down.

  Example: 100 Wh for needs of 20, 60 and 70 Wh. The first gets 20 (the part is 33), the second 40 (80 / 2), the third
  40 (40 / 1).

## Too much for everyone: by weight

- **R4.5** To split an amount **by weight**, each member gets amount × own weight / sum of the weights, rounded down.
  The Wh left over go one each to the members with the largest weight, equal weights in alphabetical order.
- **R4.6** If the surpluses are larger than the needs, the shared energy is split over the givers by weight, the
  weight being the surplus. What goes to the battery is then split by weight again, the weight being what each giver
  has left. What a giver still has after that is their part of the sale to the grid.
- If the surpluses are not larger than the needs, every giver's whole surplus is shared. If the needs are not larger
  than the surpluses, every need is covered in full.

## The six flows

- **R4.7** After settling, a member's surplus is the sum of *pool given*, *battery given* and *grid sold*, and their
  need is the sum of *pool taken*, *battery taken* and *grid bought*.
- **R4.8** Every slot sums to exactly zero over these accounts: each member (given and sold, minus taken and bought),
  the grid (bought minus sold), the battery (level before minus level after) and the loss (minus the Wh lost, R5.3).
