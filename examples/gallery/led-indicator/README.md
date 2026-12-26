# LED indicator demo

![Board render](led-indicator.png)

A very small KiCad 10 project for trying KiCad MCP Pro: a 5 V connector (J1), a
capacitor (C1), a resistor (R1, 1k) and a green LED (D1). The store review test
cases use it too.

- The electrical rule check finds no problems.
- The design rule check finds one warning on purpose: the text "5V" lies on a
  solder pad of C1, so that there is something to explain.

```bash
kicad-cli sch erc led-indicator.kicad_sch
kicad-cli pcb drc --schematic-parity led-indicator.kicad_pcb
```

Work on a copy. It is a test project and was never manufactured.
