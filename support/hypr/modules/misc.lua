----------------
----  MISC  ----
----------------

hl.config({
    -- Keep XWayland clients sharp when the monitors use fractional scaling.
    xwayland = {
        force_zero_scaling = true,
    },
    misc = {
        force_default_wallpaper = -1,
        disable_hyprland_logo   = true,
        disable_splash_rendering = true,
        background_color        = 0xff000000,
    },
})
