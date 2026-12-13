# Denali touch recovery after long sleep

## Dec 13: warm ON acknowledges but produces no Heat

On `7.4.0-rc4-Surface`, deep ran from 02:55:55 to 14:07:37 local time.
The driver reported one warm ON, no cold fallback and `mode_enabled=1`.
An eight-second gesture probe added 377 touch IRQs and zero Heat/input
frames, with no SPI transport or protocol errors reported. No post-resume
A1 failure appeared in the captured journal. A scoped driver rebind did
one cold reprobe; after an initial descriptor retry, the next gesture
probe produced 514 Heat/output frames and 256 output contacts. Private
verified captures: `touch-wake.dNTNfXEs/` and `touch-rebind.yURvEt5w/`.

The host now disables `retainAcrossSuspend`, selecting the driver's
existing OFF/cold-initialization policy, and keeps the OLED-gated A1 retry.
This is not an automatic rebind or a verified long-resume fix: rebind and
system resume are different paths. After deploying and booting the new
generation, verify `pm_sleep_mode=off`, working finger input and new Heat
frames across an ordinary long `deep` cycle.
