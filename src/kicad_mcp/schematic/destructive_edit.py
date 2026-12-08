"""Pure orchestration for explicit destructive schematic edits."""

from __future__ import annotations

import re
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..utils.sexpr import iter_root_child_spans

type ParsedRecord = dict[str, Any]
type SymbolMatch = tuple[str, int, int, ParsedRecord]
type ActiveSchematicFile = Callable[[], Path]
type ReadSchematicText = Callable[[Path], str]
type ExtractWires = Callable[[str], list[ParsedRecord]]
type WireIdMatches = Callable[[str, str], bool]
type WireSignature = Callable[[Any, Any, Any, Any], Hashable]
type ExtractBlock = Callable[[str, int], tuple[str, int]]
type ParseBlock = Callable[[str], ParsedRecord | None]
type FormatMm = Callable[[float], str]
type ReloadSchematic = Callable[[], str]
type FindPlacedSymbolBlocks = Callable[[str, str], list[SymbolMatch]]
type Point = tuple[float, float]
type WireSegment = tuple[Point, Point]
type SymbolWireAnchors = Callable[[str, str], tuple[set[Point], set[Point]] | None]
type CoordinateKey = Callable[[Any, Any], tuple[float, float]]
type SnapPoint = Callable[[float, float, bool], tuple[float, float]]
type SnapNotice = Callable[[tuple[float, ...], tuple[float, ...]], str]
type NormalizeLabelJustify = Callable[[str | None], str | None]
type SetLabelJustify = Callable[[str, str], str]

_LABEL_BLOCK_PREFIXES = ("(label", "(global_label", "(hierarchical_label")
_JUNCTION_AT_RE = re.compile(r"\(at\s+([-\d.]+)\s+([-\d.]+)\)")


def _matches_target_coords(
    parsed: ParsedRecord,
    targets: tuple[tuple[float, float], ...],
    tolerance: float = 0.05,
) -> bool:
    px, py = float(parsed["x"]), float(parsed["y"])
    return any(abs(px - tx) <= tolerance and abs(py - ty) <= tolerance for tx, ty in targets)


class TransactionalWrite(Protocol):
    """Transaction boundary used by schematic edit orchestration."""

    def __call__(
        self,
        mutator: Callable[[str], str],
        *,
        allow_node_loss: bool = False,
    ) -> str: ...


def _collect_wire_endpoints(wires: list[ParsedRecord]) -> set[tuple[float, float]]:
    ends: set[tuple[float, float]] = set()
    for wire in wires:
        ends.add((round(float(wire["x1"]), 4), round(float(wire["y1"]), 4)))
        ends.add((round(float(wire["x2"]), 4), round(float(wire["y2"]), 4)))
    return ends


def strip_junctions_without_wire_ends(
    text: str,
    extract_wires: ExtractWires,
    extract_block: ExtractBlock,
) -> tuple[str, int]:
    """Drop junction dots that no wire terminates on.

    Deleting a wire leaves its junctions behind.  The dot that marked a T no
    longer joins anything, and it is worse than cosmetic: the missing-junction
    repair treats a point that already has a junction as correct, so a stale dot
    actively suppresses the junction that belongs there.  A junction with no wire
    *ending* on it holds nothing together -- a crossing is not a connection in
    KiCad -- so it is removed.

    Conservative on purpose: a dot that any wire endpoint still lands on is kept,
    so a deliberate junction at a pin feeding two wires survives.

    Takes the two text readers it needs instead of the whole service, so the rule
    can be exercised on a bare sheet in a unit test.
    """
    ends = _collect_wire_endpoints(extract_wires(text))

    pieces: list[str] = []
    cursor = 0
    last = 0
    removed = 0
    while cursor < len(text):
        if text.startswith("(junction", cursor):
            block, length = extract_block(text, cursor)
            at = _JUNCTION_AT_RE.search(block) if block else None
            if at is not None and length:
                point = (round(float(at.group(1)), 4), round(float(at.group(2)), 4))
                if point not in ends:
                    pieces.append(text[last:cursor])
                    cursor += length
                    last = cursor
                    removed += 1
                    continue
        cursor += 1
    pieces.append(text[last:])
    return "".join(pieces), removed


def _on_segment(point: Point, segment: WireSegment) -> bool:
    """Conservative orthogonal segment contact on the normalized coordinate grid."""
    (x1, y1), (x2, y2) = segment
    x, y = point
    return (
        x1 == x2 == x
        and min(y1, y2) <= y <= max(y1, y2)
        or y1 == y2 == y
        and min(x1, x2) <= x <= max(x1, x2)
    )


def _exclusive_leaf(
    leaf: Point,
    far: Point,
    segment: WireSegment,
    other_segments: list[WireSegment],
    protected: set[Point],
) -> bool:
    if leaf == far or any(point != far and _on_segment(point, segment) for point in protected):
        return False
    return not any(
        _on_segment(leaf, other)
        or any(point != far and _on_segment(point, segment) for point in other)
        for other in other_segments
    )


def prunable_symbol_wires(
    segments: list[WireSegment], deleted: set[Point], protected: set[Point]
) -> set[WireSegment]:
    """Only prune a wire with a provably exclusive deleted-component leaf.

    A surviving pin, label, junction or other wire touching the leaf or
    interior can carry connectivity that must remain. The opposite endpoint
    is allowed to remain attached to the rest of the circuit.
    """
    if any(a[0] != b[0] and a[1] != b[1] for a, b in segments):
        return set()  # Unqualified geometry: retain rather than guess.
    result: set[WireSegment] = set()
    for index, segment in enumerate(segments):
        if not deleted.intersection(segment):
            continue
        others = segments[:index] + segments[index + 1 :]
        if any(
            leaf in deleted and _exclusive_leaf(leaf, far, segment, others, protected)
            for leaf, far in (segment, segment[::-1])
        ):
            result.add(segment)
    return result


@dataclass(frozen=True)
class SchematicDestructiveEditService:
    """Perform deterministic destructive edits through injected dependencies."""

    active_schematic_file: ActiveSchematicFile
    read_schematic_text: ReadSchematicText
    extract_wires: ExtractWires
    wire_id_matches: WireIdMatches
    wire_signature: WireSignature
    extract_block: ExtractBlock
    parse_wire_block: ParseBlock
    format_mm: FormatMm
    transactional_write: TransactionalWrite
    reload_schematic: ReloadSchematic
    find_placed_symbol_blocks: FindPlacedSymbolBlocks
    symbol_wire_anchors: SymbolWireAnchors
    parse_symbol_block: ParseBlock
    coordinate_key: CoordinateKey
    parse_label_block: ParseBlock
    parse_no_connect_block: ParseBlock
    snap_point: SnapPoint
    snap_notice: SnapNotice
    normalize_label_justify: NormalizeLabelJustify
    set_label_justify: SetLabelJustify
    transactional_write_for_reference: Callable[..., str] | None = None

    def _strip_junctions_without_wire_ends(self, text: str) -> tuple[str, int]:
        """Drop junction dots that no wire terminates on -- see the module function."""
        return strip_junctions_without_wire_ends(text, self.extract_wires, self.extract_block)

    def _mutate_delete_wire(
        self,
        current_text: str,
        target_uuid: str,
        target_signature: Hashable,
        wire_id: str,
    ) -> str:
        pieces: list[str] = []
        cursor = 0
        last = 0
        removed = False
        while cursor < len(current_text):
            if current_text.startswith("(wire", cursor):
                block, length = self.extract_block(current_text, cursor)
                parsed = self.parse_wire_block(block) if block else None
                if parsed is not None:
                    sig = self.wire_signature(
                        parsed["x1"], parsed["y1"], parsed["x2"], parsed["y2"]
                    )
                    parsed_uuid = str(parsed.get("uuid", ""))
                    if (
                        sig == target_signature
                        and parsed_uuid
                        and self.wire_id_matches(parsed_uuid, target_uuid)
                    ):
                        pieces.append(current_text[last:cursor])
                        cursor += length
                        last = cursor
                        removed = True
                        continue
            cursor += 1
        pieces.append(current_text[last:])
        if not removed:
            raise ValueError(f"Wire '{wire_id}' could not be removed.")
        return self._strip_junctions_without_wire_ends("".join(pieces))[0]

    def delete_wire(self, wire_id: str) -> str:
        """Delete one wire selected by UUID or unique UUID prefix."""
        schematic_file = self.active_schematic_file()
        current = self.read_schematic_text(schematic_file)
        matches = [
            wire
            for wire in self.extract_wires(current)
            if wire.get("uuid") and self.wire_id_matches(str(wire["uuid"]), wire_id)
        ]
        if not matches:
            return f"Wire '{wire_id}' was not found in the active schematic."
        if len(matches) > 1:
            matching_ids = ", ".join(str(wire["uuid"]) for wire in matches[:5])
            return f"Wire identifier '{wire_id}' is ambiguous. Matching UUIDs: {matching_ids}"

        target = matches[0]
        target_signature = self.wire_signature(
            target["x1"],
            target["y1"],
            target["x2"],
            target["y2"],
        )
        target_uuid = str(target["uuid"])

        try:
            self.transactional_write(
                lambda text: self._mutate_delete_wire(text, target_uuid, target_signature, wire_id),
                allow_node_loss=True,
            )
        except ValueError as exc:
            return str(exc)
        return (
            f"{self.reload_schematic()}\n"
            f"Deleted wire '{target['uuid']}' from "
            f"({self.format_mm(float(target['x1']))}, {self.format_mm(float(target['y1']))}) to "
            f"({self.format_mm(float(target['x2']))}, {self.format_mm(float(target['y2']))})."
        )

    def _is_prunable_wire(self, block: str, prunable: set[WireSegment]) -> bool:
        wire = self.parse_wire_block(block)
        if wire is None:
            return False
        start = self.coordinate_key(wire["x1"], wire["y1"])
        end = self.coordinate_key(wire["x2"], wire["y2"])
        return (start, end) in prunable or (end, start) in prunable

    def _mutate_delete_symbol(
        self,
        current: str,
        reference: str,
        prunable: set[WireSegment],
    ) -> tuple[str, int, int]:
        pieces: list[str] = []
        last = 0
        removed_wires = 0
        removed_symbols = 0
        for kind, start, end in iter_root_child_spans(current):
            block = current[start:end]
            if kind == "symbol":
                parsed = self.parse_symbol_block(block)
                if parsed is None or parsed["reference"] != reference:
                    continue
                removed_symbols += 1
            elif kind == "wire" and self._is_prunable_wire(block, prunable):
                removed_wires += 1
            else:
                continue
            pieces.append(current[last:start])
            last = end
        if not removed_symbols:
            raise ValueError(f"Reference '{reference}' was not found in the schematic.")
        pieces.append(current[last:])
        return "".join(pieces), removed_wires, removed_symbols

    def delete_symbol(self, reference: str) -> str:
        """Delete placed symbol blocks and prune only exclusive attached wire leaves."""
        removed_wire_count = 0
        removed_symbol_count = 0

        def mutator(current: str) -> str:
            nonlocal removed_symbol_count, removed_wire_count
            matches = self.find_placed_symbol_blocks(current, reference)
            if not matches:
                raise ValueError(f"Reference '{reference}' was not found in the schematic.")
            anchors = self.symbol_wire_anchors(current, reference)
            prunable: set[WireSegment] = set()
            if anchors is not None:
                segments = [
                    (
                        self.coordinate_key(wire["x1"], wire["y1"]),
                        self.coordinate_key(wire["x2"], wire["y2"]),
                    )
                    for wire in self.extract_wires(current)
                ]
                prunable = prunable_symbol_wires(segments, *anchors)
            new_text, removed_wire_count, removed_symbol_count = self._mutate_delete_symbol(
                current, reference, prunable
            )
            return new_text

        try:
            if self.transactional_write_for_reference is None:
                self.transactional_write(mutator, allow_node_loss=True)
            else:
                self.transactional_write_for_reference(reference, mutator, allow_node_loss=True)
        except ValueError as exc:
            return str(exc)

        return (
            f"{self.reload_schematic()}\n"
            f"Deleted {removed_symbol_count} symbol block(s) for '{reference}' "
            f"and {removed_wire_count} directly connected wire(s)."
        )

    def _mutate_delete_label(
        self,
        current: str,
        name: str,
        targets: tuple[tuple[float, float], ...],
    ) -> tuple[str, int]:
        pieces: list[str] = []
        cursor = 0
        last = 0
        removed = 0
        while cursor < len(current):
            if current.startswith(_LABEL_BLOCK_PREFIXES, cursor):
                block, length = self.extract_block(current, cursor)
                parsed = self.parse_label_block(block) if block else None
                if (
                    parsed is not None
                    and parsed["name"] == name
                    and _matches_target_coords(parsed, targets)
                ):
                    pieces.append(current[last:cursor])
                    cursor += length
                    last = cursor
                    removed += 1
                    continue
            cursor += 1
        pieces.append(current[last:])
        return "".join(pieces), removed

    def delete_label(self, name: str, x_mm: float, y_mm: float) -> str:
        """Delete matching label blocks at raw or grid-snapped coordinates."""
        snapped_x, snapped_y = self.snap_point(x_mm, y_mm, True)
        targets = ((x_mm, y_mm), (snapped_x, snapped_y))
        removed = 0

        def mutator(current: str) -> str:
            nonlocal removed
            new_text, removed = self._mutate_delete_label(current, name, targets)
            if removed == 0:
                raise ValueError(
                    f"No label '{name}' found near "
                    f"({self.format_mm(x_mm)}, {self.format_mm(y_mm)})."
                )
            return new_text

        try:
            self.transactional_write(mutator, allow_node_loss=True)
        except ValueError as exc:
            return str(exc)
        return (
            f"{self.reload_schematic()}\n"
            f"Deleted {removed} label(s) '{name}' at "
            f"({self.format_mm(x_mm)}, {self.format_mm(y_mm)})."
        )

    def _mutate_delete_no_connect(
        self,
        current: str,
        targets: tuple[tuple[float, float], ...],
    ) -> tuple[str, int]:
        pieces: list[str] = []
        cursor = 0
        last = 0
        removed = 0
        while cursor < len(current):
            if current.startswith("(no_connect", cursor):
                block, length = self.extract_block(current, cursor)
                parsed = self.parse_no_connect_block(block) if block else None
                if parsed is not None and _matches_target_coords(parsed, targets):
                    pieces.append(current[last:cursor])
                    cursor += length
                    last = cursor
                    removed += 1
                    continue
            cursor += 1
        pieces.append(current[last:])
        return "".join(pieces), removed

    def delete_no_connect(self, x_mm: float, y_mm: float) -> str:
        """Delete no-connect marker(s) at raw or grid-snapped coordinates."""
        snapped_x, snapped_y = self.snap_point(x_mm, y_mm, True)
        targets = ((x_mm, y_mm), (snapped_x, snapped_y))
        removed = 0

        def mutator(current: str) -> str:
            nonlocal removed
            new_text, removed = self._mutate_delete_no_connect(current, targets)
            if removed == 0:
                raise ValueError(
                    f"No no-connect marker found near "
                    f"({self.format_mm(x_mm)}, {self.format_mm(y_mm)})."
                )
            return new_text

        try:
            self.transactional_write(mutator, allow_node_loss=True)
        except ValueError as exc:
            return str(exc)
        return (
            f"{self.reload_schematic()}\n"
            f"Deleted {removed} no-connect marker(s) at "
            f"({self.format_mm(x_mm)}, {self.format_mm(y_mm)})."
        )

    def _mutate_move_label(
        self,
        current: str,
        name: str,
        x_mm: float,
        y_mm: float,
        target_x: float,
        target_y: float,
        new_rotation: int | None,
        tolerance: float = 0.05,
    ) -> tuple[str, int]:
        pieces: list[str] = []
        cursor = 0
        last = 0
        moved = 0
        while cursor < len(current):
            if moved == 0 and current.startswith(_LABEL_BLOCK_PREFIXES, cursor):
                block, length = self.extract_block(current, cursor)
                parsed = self.parse_label_block(block) if block else None
                if (
                    parsed is not None
                    and parsed["name"] == name
                    and abs(float(parsed["x"]) - x_mm) <= tolerance
                    and abs(float(parsed["y"]) - y_mm) <= tolerance
                ):
                    rotation = (
                        int(parsed["rotation"]) if new_rotation is None else int(new_rotation)
                    )
                    updated_block = re.sub(
                        r"\(at\s+[-\d.]+\s+[-\d.]+\s+[-\d.]+\)",
                        f"(at {self.format_mm(target_x)} {self.format_mm(target_y)} {rotation})",
                        block,
                        count=1,
                    )
                    pieces.append(current[last:cursor])
                    pieces.append(updated_block)
                    cursor += length
                    last = cursor
                    moved += 1
                    continue
            cursor += 1
        pieces.append(current[last:])
        return "".join(pieces), moved

    def move_label(
        self,
        name: str,
        x_mm: float,
        y_mm: float,
        new_x_mm: float,
        new_y_mm: float,
        new_rotation: int | None,
        snap_to_grid: bool,
    ) -> str:
        """Move the first matching label and optionally update its rotation."""
        target_x, target_y = self.snap_point(new_x_mm, new_y_mm, snap_to_grid)
        snap_note = self.snap_notice((new_x_mm, new_y_mm), (target_x, target_y))
        moved = 0

        def mutator(current: str) -> str:
            nonlocal moved
            new_text, moved = self._mutate_move_label(
                current, name, x_mm, y_mm, target_x, target_y, new_rotation
            )
            if moved == 0:
                raise ValueError(
                    f"No label '{name}' found near "
                    f"({self.format_mm(x_mm)}, {self.format_mm(y_mm)})."
                )
            return new_text

        try:
            self.transactional_write(mutator)
        except ValueError as exc:
            return str(exc)
        lines = [
            self.reload_schematic(),
            f"Moved label '{name}' to ({target_x:.2f}, {target_y:.2f}) mm.",
        ]
        if snap_note:
            lines.append(snap_note)
        return "\n".join(lines)

    def _mutate_modify_label(
        self,
        current: str,
        name: str,
        x_mm: float,
        y_mm: float,
        resolved_justify: str,
        tolerance: float = 0.05,
    ) -> tuple[str, int]:
        pieces: list[str] = []
        cursor = 0
        last = 0
        modified = 0
        while cursor < len(current):
            if modified == 0 and current.startswith(_LABEL_BLOCK_PREFIXES, cursor):
                block, length = self.extract_block(current, cursor)
                parsed = self.parse_label_block(block) if block else None
                if (
                    parsed is not None
                    and parsed["name"] == name
                    and abs(float(parsed["x"]) - x_mm) <= tolerance
                    and abs(float(parsed["y"]) - y_mm) <= tolerance
                ):
                    updated_block = self.set_label_justify(block, resolved_justify)
                    pieces.append(current[last:cursor])
                    pieces.append(updated_block)
                    cursor += length
                    last = cursor
                    modified += 1
                    continue
            cursor += 1
        pieces.append(current[last:])
        return "".join(pieces), modified

    def modify_label(
        self,
        name: str,
        x_mm: float,
        y_mm: float,
        justify: str,
    ) -> str:
        """Change justification on the first matching label."""
        resolved_justify = self.normalize_label_justify(justify) or ""
        modified = 0

        def mutator(current: str) -> str:
            nonlocal modified
            new_text, modified = self._mutate_modify_label(
                current, name, x_mm, y_mm, resolved_justify
            )
            if modified == 0:
                raise ValueError(
                    f"No label '{name}' found near "
                    f"({self.format_mm(x_mm)}, {self.format_mm(y_mm)})."
                )
            return new_text

        try:
            self.transactional_write(mutator)
        except ValueError as exc:
            return str(exc)

        justify_desc = resolved_justify or "none (centered)"
        return (
            f"{self.reload_schematic()}\n"
            f"Set justify='{justify_desc}' on label '{name}' at "
            f"({self.format_mm(x_mm)}, {self.format_mm(y_mm)})."
        )
