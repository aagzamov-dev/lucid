# Stage recovery and development status

This copy is prepared for review. It has not been installed or activated in the running desktop.

The controller writes a session-specific recovery journal before moving any application. Parking workspace names also include the original workspace number, so windows can be returned even if the journal is damaged. Journal entries match both window identity and process ID to avoid restoring a different window after address reuse.

If the shell stops responding, the controller's watchdog restores windows after roughly six seconds without a heartbeat. Disabling Stage, unloading the Hyprland config, or removing a monitor also restores windows. Stage will remain off after a configuration reload until selected again.

After a future installation, this command requests recovery without closing applications.

```sh
hyprctl eval 'require("modules.stage_manager").recover()'
```

If the Stage module cannot load, a window can still be moved back using Hyprland's ordinary dispatcher. Read the source number from its workspace name, such as `special:lucid-stage-1`, and use the actual address from `hyprctl clients -j`.

```sh
hyprctl eval 'hl.dispatch(hl.dsp.window.move({window="address:0xACTUAL_ADDRESS", workspace=1, follow=false}))'
```

These commands are rescue instructions only. They were not executed during development. Keep the journal until every window has been returned. Do not kill the compositor to recover parked windows.

The installed Lua and Quickshell APIs do not expose reliable transient parent relationships. Known file chooser and portal windows keep their ordinary placement. Ambiguous windows remain independently accessible. Existing Hyprland window groups are excluded from Stage management. Exact parent-dialog grouping remains a limitation requiring future compositor support or a verified parent API.

Visual transitions use captured content and then hand control back to real application windows. Live capture availability, fractional scaling and animation continuity require the user's later visual test. Mock regression checks cover placement, recovery and mode selection without connecting to Hyprland.

Stage sizing uses physical Lua monitor dimensions divided by scale, subtracts logical reserved space, and centers integer window geometry inside that area. Managed Stage windows remain windowed and large applications are capped at 75% usable width and 80% usable height. Fullscreen is never restored while switching Stage applications. Float setters use Hyprland’s enable/disable actions, which are idempotent. Controller failures keep their original error after automatic recovery, and the read-only status() API exposes heartbeat readiness.

Stage also keeps parked windows floating. The existing float binding is routed to windowed maximize only for managed Stage windows. Saved maximize geometry lives with the existing recovery entry and never changes true fullscreen. Preview activation scopes cursor.no_warps across parking, focus and error recovery, then restores its exact previous boolean value. No user keybind JSON migration is required for this routing.
