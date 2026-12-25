# Rules 5: the battery

- **R5.1** The battery has a **capacity** and a **limit**, both in Wh. In one slot at most the limit goes in and at
  most the limit comes out. Its level stays between 0 and the capacity. It passes from slot to slot, day to day and
  month to month unchanged.

## Charging

- **R5.2** The battery accepts the smallest of: the surplus left after sharing, the limit, and free room × 10 / 9
  rounded down. The free room is the capacity minus the level.
- **R5.3** Of what it accepts, 1 Wh is lost for every full 10 Wh. The rest raises the level: 100 Wh raise it by 90, 19
  Wh by 18, and 9 Wh by 9. Nothing is lost when energy comes out.

## Taking energy out

- **R5.4** In a slot with need left after sharing, the **offer** is the smaller of the level and the limit.
- **R5.5** Each active member has a **right** to offer × own beams / beams of all active members, rounded down.
  Members without a need count in the sum too. A member takes the smaller of their right and the need they have left.
- **R5.6** A right that is not used is not passed on, even when another member then has to buy from the grid. The
  energy stays in the battery.

## Who pays for the losses

- **R5.7** Givers are paid for everything the battery accepted from them, the lost part included. Takers pay only for
  what they take.
- **R5.8** The month's losses are added up and split over the members by weight (R4.5), the weight being their
  beam-days (R2.9). Each member pays for their part at the loss price (R6.7), whether they used the battery or not.
