# Rules 3: metering

## Readings

- **R3.1** A reading says how many Wh a member produced and used in one slot of one day. Neither is negative, and a
  hearth member never produces anything.
- **R3.2** Refused, whether the member is active on that day or not: a reading that breaks R3.1, one for an unknown
  member, one for a slot the day does not have (R1.4), and a second one for the same member, day and slot.

## Missing readings

- **R3.3** If an active member has no reading for a slot, their production counts as 0. Their use is that of the
  nearest earlier slot of the same day that was read, or, when no earlier one was, of the nearest later one.
- **R3.4** An active member without a single reading on a day cannot be settled: the month is refused until there is
  one.

## Surplus and need

- **R3.5** A member's own production covers their own use in the same slot first. What is left of the production is
  the **surplus**; what is left of the use is the **need**. A member never has both in one slot.
- **R3.6** A surplus of less than 10 Wh is a **crumb** and counts as 0: nobody gets it and nobody is paid for it. A
  need counts from the first Wh.
