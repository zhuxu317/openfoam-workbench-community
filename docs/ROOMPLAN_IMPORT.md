# Saved RoomPlan Cases

The iPad companion, RoomPlan import and bundled examples have been retired.
RoomPlan Cases are omitted from Load Case. An existing Case under a configured
case root can still open from its saved project URL or exact case path through
`POST /case/load`. Back up the entire Case directory to retain the geometry and
simulation files together.

Capture evidence lives in `.prepfoam/room_capture/`. If an older Case lacks
`locationInMesh`, Workbench can recover an interior mesh seed from
`normalized-room.json`. Its coordinates are in metres in a right-handed Z-up
frame.

- [Normalized room schema](schemas/prepfoam-room-capture-1.0.schema.json)
- [Legacy capture bundle schema](schemas/prepfoam-room-capture-bundle-1.0.schema.json)
