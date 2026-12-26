# Use KiCad from Claude, ChatGPT and other AI apps

KiCad MCP Cloud lets an AI app in your browser or on your phone work on a KiCad
project that is on your own computer. KiCad and your files stay there. This is
an independent open-source project. It is not made or endorsed by the KiCad
project.

If your AI app runs on the same computer as KiCad, you do not need Cloud or an
account. See [Installation](../installation.md).

## What you need

- KiCad 10 on Windows, macOS or Linux
- a Google or GitHub account to sign in
- an AI app that accepts remote MCP servers, such as Claude or ChatGPT
- the computer with KiCad switched on and online while the AI app works

## Set up

1. **Connect your computer.** Open
   [kicad-mcp-pro.oaslananka.dev/devices](https://kicad-mcp-pro.oaslananka.dev/devices)
   on the computer with KiCad and sign in. On Windows, download and open the
   small app. On macOS and Linux, run the command from that page. Check that the
   code in the app and the code in the browser match, then approve.
2. **Add a project.** On the **Projects** page, choose **Add project** and pick
   the folder that holds your `.kicad_pro` file. Nothing else on the computer is
   shared.
3. **Connect your AI app.** Add this address as a custom connector, also called
   an MCP server, and sign in when the app asks:

    ```text
    https://kicad-mcp-pro.oaslananka.dev/mcp
    ```

4. **Choose the access.** Back on **Projects**, set each AI app to **Off**,
   **Read** or **Edit** for each project.

## Try it

Any project works. To follow the examples exactly, download the small
[LED indicator demo](https://github.com/oaslananka/kicad-mcp-pro/tree/main/examples/gallery/led-indicator).

| Ask | You get |
| --- | --- |
| List my KiCad projects and check the schematic for electrical errors. | The result of KiCad's electrical rule check. The demo has no errors. |
| Run the board rule check and explain each problem in plain words. | The result of the design rule check. The demo has one deliberate warning: a text on a solder pad. |
| What is connected to the GND net in my schematic? | The parts and pins on that net |
| Find a 555 timer in my symbol libraries and show its description. | Symbols from the libraries installed on your computer |
| Change resistor R1 to 2.2k and update the board to match. | The new value in the schematic and on the board. This needs **Edit**. |

## Edits and undo

- An AI app can change a project only while you have set it to **Edit**.
- Your computer saves a backup before every edit. To go back, choose **Undo last
  edit** in the app, or run `kicad-mcp-pro cloud undo`.
- If the project is open in KiCad, reload it there after an edit and before you
  save. Otherwise your open copy replaces the change.
- A clean check does not mean that a board is ready to manufacture. Review the
  design yourself.

## Stop sharing

Each of these works on its own:

- set the project to **Off** on the **Projects** page
- remove the AI app on the **AI apps** page
- pause or quit the app on your computer

## If something does not work

| What you see | What to do |
| --- | --- |
| The computer is offline, or `device_not_connected` | Open KiCad MCP Pro on that computer and check its internet connection. Your projects and permissions are kept. |
| The AI app finds no project, or `project_not_granted` | Open **Projects** and set the project to **Read** or **Edit** for that app. |
| `project_edit_permission_required` | Set the project to **Edit** for that app. |
| `insufficient_scope_write_required` | The app was connected for reading only. Remove it on the **AI apps** page, add it again and approve editing. |
| `local_tool_unavailable` or `local_tool_contract_mismatch` | Update the app on your computer: choose **Download the latest version** on the **Computers** page. |
| A check takes long, or the computer is busy | Large boards can take up to a minute. Ask for one check at a time. |
| `local_mcp_operation_unconfirmed` after an edit | The answer was lost, so the edit may have been made. Look at the project before you ask again. |
| KiCad was not found | Install KiCad 10, then restart the app on your computer. |
| `Environment variable HOME is empty` on Linux | KiCad 10 does not start its checks when the path of your home folder has letters such as `ü`. Use an account whose home folder has only plain letters. |
| The AI app does not show new tools | Disconnect the connector in the AI app and connect it again. |

More help: [support page](https://kicad-mcp-pro.oaslananka.dev/support) or
[info@oaslananka.dev](mailto:info@oaslananka.dev). What is stored and what only
passes through is described in the
[privacy policy](https://kicad-mcp-pro.oaslananka.dev/privacy).
