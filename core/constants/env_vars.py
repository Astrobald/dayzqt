"""Environment variable names for audio, display, and game configuration.

Centralized to avoid typos and ease refactoring.
"""

from typing import Final

# Audio backend
SDL_AUDIODRIVER: Final[str] = "SDL_AUDIODRIVER"
AUDIODEV: Final[str] = "AUDIODEV"
PULSE_LATENCY_MSEC: Final[str] = "PULSE_LATENCY_MSEC"

# Overlay
LD_PRELOAD: Final[str] = "LD_PRELOAD"

# Loader variables stripped from the inherited Steam subprocess environment
# (see SteamIntegrationService._build_base_steam_environment). Variables the
# user sets explicitly via Launch Options live in localconfig.vdf and are
# unaffected. LD_LIBRARY_PATH is deliberately NOT stripped: legitimate
# GPU/driver setups rely on it when DayZQt is launched from a configured
# shell.
LOADER_ENV_VARS: Final[frozenset[str]] = frozenset({LD_PRELOAD, "NODE_OPTIONS"})
LOADER_ENV_VAR_PREFIXES: Final[tuple[str, ...]] = ("DYLD_",)

# Wayland / Display
SDL_VIDEODRIVER: Final[str] = "SDL_VIDEODRIVER"
QT_QPA_PLATFORM: Final[str] = "QT_QPA_PLATFORM"
GDK_BACKEND: Final[str] = "GDK_BACKEND"
WAYLAND_DISPLAY: Final[str] = "WAYLAND_DISPLAY"

# Standard audio/display environment variables (validated for security)
# Custom variables added via settings are not restricted by this list
STANDARD_ENV_VARS: Final[set[str]] = {
    SDL_AUDIODRIVER,
    AUDIODEV,
    PULSE_LATENCY_MSEC,
    LD_PRELOAD,
    SDL_VIDEODRIVER,
    QT_QPA_PLATFORM,
    GDK_BACKEND,
    WAYLAND_DISPLAY,
}

# Suggestions offered by the Custom Variables autocompletion in Settings.
# Beyond the standard/managed names, this includes common Proton/Steam/Vulkan
# variables users typically set by hand (not restricted by any allowlist).
ENV_VAR_SUGGESTIONS: Final[tuple[str, ...]] = tuple(
    sorted(
        STANDARD_ENV_VARS
        | {
            "AMD_VULKAN_ICD",
            "ANV_ENABLE_PIPELINE_CACHE",
            "DISPLAY",
            "DRI_PRIME",
            "DXVK_CONFIG_FILE",
            "DXVK_FILTER_DEVICE_NAME",
            "DXVK_FRAME_RATE",
            "DXVK_HUD",
            "DXVK_LOG_LEVEL",
            "DXVK_LOG_PATH",
            "DXVK_STATE_CACHE",
            "DXVK_STATE_CACHE_PATH",
            "ENABLE_HDR_WSI",
            "ENABLE_LAYER_MESA_ANTI_LAG",
            "ENABLE_VKBASALT",
            "GALLIUM_DRIVER",
            "GAMEMODE_AUTO_SUSPEND",
            "GAMEMODE_LOG_LEVEL",
            "GAMEMODE_PRIORITY",
            "GAMEMODERUNEXEC",
            "__GL_ALLOW_UNOFFICIAL_PROTOCOL",
            "__GL_GSYNC_ALLOWED",
            "__GL_SYNC_TO_VBLANK",
            "__GL_THREADED_OPTIMIZATIONS",
            "__GLX_VENDOR_LIBRARY_NAME",
            "INTEL_DEBUG",
            "LIBGL_ALWAYS_SOFTWARE",
            "MANGOHUD",
            "MANGOHUD_BENCHMARK",
            "MANGOHUD_CONFIG",
            "MANGOHUD_CONFIGFILE",
            "MANGOHUD_DLSYM",
            "MANGOHUD_OUTPUT",
            "MESA_DISK_CACHE_SINGLE_FILE",
            "MESA_GLES_VERSION_OVERRIDE",
            "MESA_GL_VERSION_OVERRIDE",
            "MESA_LOADER_DRIVER_OVERRIDE",
            "MESA_NO_ERROR",
            "MESA_SHADER_CACHE_DIR",
            "MESA_SHADER_CACHE_MAX_SIZE",
            "NOUVEAU_ENABLE_CRC",
            "__NV_PRIME_RENDER_OFFLOAD",
            "PIPEWIRE_LATENCY",
            "PROTON_DISABLE_NVAPI",
            "PROTON_DLSS_INDICATOR",
            "PROTON_DLSS_UPGRADE",
            "PROTON_DXVK_LOWLATENCY",
            "PROTON_ENABLE_HDR",
            "PROTON_ENABLE_WAYLAND",
            "PROTON_FORCE_LARGE_ADDRESS_AWARE",
            "PROTON_FSR3_UPGRADE",
            "PROTON_FSR4_INDICATOR",
            "PROTON_FSR4_RDNA3_UPGRADE",
            "PROTON_FSR4_UPGRADE",
            "PROTON_HIDE_NVIDIA_GPU",
            "PROTON_LOCAL_SHADER_CACHE",
            "PROTON_LOG",
            "PROTON_MLFG_UPGRADE",
            "PROTON_NO_D3D11",
            "PROTON_NO_D3D12",
            "PROTON_NO_FSYNC",
            "PROTON_NO_NTSYNC",
            "PROTON_NO_STEAM_XINPUT",
            "PROTON_NO_XIM",
            "PROTON_USE_NTSYNC",
            "PROTON_USE_WINED3D",
            "PROTON_XESS_UPGRADE",
            "RADV_DEBUG",
            "RADV_PERFTEST",
            "STAGING_SHARED_MEMORY",
            "STAGING_WRITECOPY",
            "STEAM_COMPAT_CLIENT_INSTALL_PATH",
            "STEAM_COMPAT_DATA_PATH",
            "STEAM_FORCE_DESKTOPUI_SCALING",
            "VKBASALT_CONFIG_FILE",
            "VKBASALT_LOG_FILE",
            "VKBASALT_LOG_LEVEL",
            "VKD3D_CONFIG",
            "VKD3D_DEBUG",
            "VKD3D_DISABLE_EXTENSIONS",
            "VKD3D_FILTER_DEVICE_NAME",
            "VKD3D_FRAME_RATE",
            "VKD3D_LOG_FILE",
            "VKD3D_QUEUE_PROFILE",
            "VKD3D_SHADER_CACHE_PATH",
            "VKD3D_SHADER_DEBUG",
            "VKD3D_SHADER_DUMP_PATH",
            "VKD3D_VULKAN_DEVICE",
            "VK_ICD_FILENAMES",
            "__VK_LAYER_MESA_device_select",
            "WINEARCH",
            "WINEDEBUG",
            "WINE_DISABLE_FAST_SYNC",
            "WINEDLLOVERRIDES",
            "WINE_ENABLE_IPV6",
            "WINEESYNC",
            "WINEFSYNC",
            "WINE_FULLSCREEN_FSR",
            "WINE_FULLSCREEN_FSR_CUSTOM_MODE",
            "WINE_FULLSCREEN_FSR_MODE",
            "WINE_FULLSCREEN_FSR_STRENGTH",
            "WINE_FULLSCREEN_INTEGER_SCALING",
            "WINE_LARGE_ADDRESS_AWARE",
            "WINE_MONO_OVERRIDES",
            "WINEPREFIX",
            "WINE_VULKAN_BIAS_ALL_SAMPLER",
            "WINE_VULKAN_NEGATIVE_MIP_BIAS",
            "XMODIFIERS",
            "GTK_IM_MODULE",
            "QT_IM_MODULE",
        }
    )
)

# Known value suggestions for specific environment variables.
# Used by the env var editor to offer dropdowns or autocomplete for values.
# Convention: first value = default, remaining = alternative choices.
KNOWN_VALUE_SUGGESTIONS: Final[dict[str, tuple[str, ...]]] = {
    "AMD_VULKAN_ICD": ("RADV", "AMDVLK"),
    "ANV_ENABLE_PIPELINE_CACHE": ("0", "1"),
    "DISPLAY": (":0",),
    "DRI_PRIME": ("0", "1", "pci-0000_01_00_0"),
    "DXVK_CONFIG_FILE": ("<path>",),
    "DXVK_FRAME_RATE": ("0", "60", "144"),
    "DXVK_HUD": ("0", "1", "fps", "full", "fps,memory,gpuload"),
    "DXVK_LOG_LEVEL": ("none", "info", "warn", "error"),
    "DXVK_LOG_PATH": ("<path>",),
    "DXVK_STATE_CACHE": ("1", "0"),
    "DXVK_STATE_CACHE_PATH": ("<path>", "0"),
    "ENABLE_HDR_WSI": ("0", "1"),
    "ENABLE_LAYER_MESA_ANTI_LAG": ("1", "0"),
    "ENABLE_VKBASALT": ("0", "1"),
    "GALLIUM_DRIVER": ("llvmpipe", "radeonsi", "zink", "softpipe"),
    "GAMEMODE_AUTO_SUSPEND": ("0", "1"),
    "GAMEMODE_LOG_LEVEL": ("info", "debug"),
    "GAMEMODE_PRIORITY": ("0", "-5", "5"),
    "GDK_BACKEND": ("wayland", "x11"),
    "__GL_ALLOW_UNOFFICIAL_PROTOCOL": ("0", "1"),
    "__GL_GSYNC_ALLOWED": ("0", "1"),
    "__GL_SYNC_TO_VBLANK": ("0", "1"),
    "__GL_THREADED_OPTIMIZATIONS": ("0", "1"),
    "__GLX_VENDOR_LIBRARY_NAME": ("nvidia",),
    "LIBGL_ALWAYS_SOFTWARE": ("0", "1"),
    "MANGOHUD": ("0", "1"),
    "MANGOHUD_BENCHMARK": ("0", "1"),
    "MANGOHUD_CONFIGFILE": ("<path>",),
    "MANGOHUD_DLSYM": ("0", "1"),
    "MESA_DISK_CACHE_SINGLE_FILE": ("1", "0"),
    "MESA_GLES_VERSION_OVERRIDE": ("3.2",),
    "MESA_GL_VERSION_OVERRIDE": ("4.5",),
    "MESA_NO_ERROR": ("0", "1"),
    "MESA_SHADER_CACHE_DIR": ("<path>",),
    "MESA_SHADER_CACHE_MAX_SIZE": (
        "1G",
        "2G",
        "4G",
        "8G",
        "10G",
    ),
    "NOUVEAU_ENABLE_CRC": ("0", "1"),
    "__NV_PRIME_RENDER_OFFLOAD": ("0", "1"),
    "PIPEWIRE_LATENCY": ("128/48000", "256/48000", "512/48000"),
    "PROTON_DISABLE_NVAPI": ("1", "0"),
    "PROTON_DLSS_INDICATOR": ("0", "1"),
    "PROTON_DLSS_UPGRADE": ("1", "310.2"),
    "PROTON_DXVK_LOWLATENCY": ("1", "0"),
    "PROTON_ENABLE_HDR": ("0", "1"),
    "PROTON_ENABLE_WAYLAND": ("0", "1"),
    "PROTON_FORCE_LARGE_ADDRESS_AWARE": ("1", "0"),
    "PROTON_FSR3_UPGRADE": ("0", "1"),
    "PROTON_FSR4_INDICATOR": ("0", "1"),
    "PROTON_FSR4_RDNA3_UPGRADE": ("0", "1"),
    "PROTON_FSR4_UPGRADE": ("1", "4.0.1"),
    "PROTON_HIDE_NVIDIA_GPU": ("0", "1"),
    "PROTON_LOCAL_SHADER_CACHE": ("1", "0"),
    "PROTON_LOG": ("1", "debug"),
    "PROTON_MLFG_UPGRADE": ("0", "1"),
    "PROTON_NO_D3D11": ("1", "0"),
    "PROTON_NO_D3D12": ("1", "0"),
    "PROTON_NO_FSYNC": ("1", "0"),
    "PROTON_NO_NTSYNC": ("0", "1"),
    "PROTON_NO_STEAM_XINPUT": ("1", "0"),
    "PROTON_NO_XIM": ("1", "0"),
    "PROTON_USE_NTSYNC": ("1", "0"),
    "PROTON_USE_WINED3D": ("1", "0"),
    "PROTON_XESS_UPGRADE": ("0", "1"),
    "PULSE_LATENCY_MSEC": ("40", "50", "60"),
    "QT_QPA_PLATFORM": ("wayland", "xcb"),
    "RADV_DEBUG": ("nocache", "nofastclears"),
    "RADV_PERFTEST": ("gpl,nggc", "aco", "rt", "mesh_shaders", "nggc"),
    "SDL_AUDIODRIVER": ("alsa", "pulse", "pipewire"),
    "SDL_VIDEODRIVER": ("wayland", "x11"),
    "STAGING_SHARED_MEMORY": ("1", "0"),
    "STAGING_WRITECOPY": ("1", "0"),
    "STEAM_COMPAT_CLIENT_INSTALL_PATH": ("<path>",),
    "STEAM_COMPAT_DATA_PATH": ("<path>",),
    "STEAM_FORCE_DESKTOPUI_SCALING": ("1", "1.5", "2"),
    "VKBASALT_CONFIG_FILE": ("<path>",),
    "VKBASALT_LOG_FILE": ("<path>",),
    "VKBASALT_LOG_LEVEL": ("none", "error", "warn", "info", "debug"),
    "VKD3D_DEBUG": ("none", "err", "warn", "trace"),
    "VKD3D_FRAME_RATE": ("60", "70", "120"),
    "VKD3D_LOG_FILE": ("<path>",),
    "VKD3D_QUEUE_PROFILE": ("0", "1"),
    "VKD3D_SHADER_CACHE_PATH": ("<path>", "0"),
    "VKD3D_SHADER_DEBUG": ("none", "trace"),
    "VKD3D_SHADER_DUMP_PATH": ("<path>",),
    "VKD3D_VULKAN_DEVICE": ("0", "1", "2"),
    "VK_ICD_FILENAMES": ("<path>",),
    "__VK_LAYER_MESA_device_select": ("0", "1"),
    "WAYLAND_DISPLAY": ("wayland-0",),
    "WINEARCH": ("win64", "win32"),
    "WINE_DISABLE_FAST_SYNC": ("0", "1"),
    "WINE_ENABLE_IPV6": ("0", "1"),
    "WINEESYNC": ("0", "1"),
    "WINEFSYNC": ("0", "1"),
    "WINE_FULLSCREEN_FSR": ("0", "1"),
    "WINE_FULLSCREEN_FSR_MODE": ("ultra", "quality", "balanced", "performance"),
    "WINE_FULLSCREEN_FSR_STRENGTH": ("2", "0", "1", "3", "4", "5"),
    "WINE_FULLSCREEN_INTEGER_SCALING": ("0", "1"),
    "WINE_LARGE_ADDRESS_AWARE": ("0", "1"),
    "WINEPREFIX": ("<path>",),
    "WINE_VULKAN_BIAS_ALL_SAMPLER": ("0", "1"),
    "WINE_VULKAN_NEGATIVE_MIP_BIAS": ("38", "58", "79", "100"),
    "MANGOHUD_CONFIG": (
        "fps,cpu_temp,gpu_temp",
        "full",
        "no_display",
        "position=top-right",
        "position=top-left",
        "font_size=<px>",
        "legacy_layout=0",
    ),
    "WINEDEBUG": (
        "-all",
        "+all",
        "+relay",
        "+seh",
        "+tid",
        "+loaddll",
        "+reg",
        "+msgbox",
        "+translation",
        "+err",
        "+warn",
        "+fixme",
        "+trace",
    ),
    "WINEDLLOVERRIDES": (
        '"d3d11=n,b"',
        '"dxgi=n,b"',
        '"winhttp=n,b"',
        '"xaudio2_7=n,b"',
        '"msvcrt=n,b"',
        '"dinput8=n,b"',
        '"bcrypt=n,b"',
        '"winmm=n,b"',
        '"nvapi,nvapi64=n,b"',
        '"d3d9=n,b"',
        '"vulkan-1=n,b"',
    ),
    "GAMEMODERUNEXEC": (
        "optirun",
        "env DRI_PRIME=1",
        "env __NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia",
    ),
    "VKD3D_CONFIG": (
        "dxr",
        "dxr12",
        "nodxr",
        "force_static_cbv",
        "single_queue",
        "no_upload_hvv",
        "force_host_cached",
        "vk_debug",
        "skip_application_workarounds",
    ),
    # Input-method variables: known names, but the value is free-form (no
    # curated choices). An empty tuple behaves like an absent entry in both
    # consumers (plain line edit, no value completion).
    "XMODIFIERS": (),
    "GTK_IM_MODULE": (),
    "QT_IM_MODULE": (),
}

# Path-like variable suffixes used to detect filesystem path variables.
PATH_VAR_SUFFIXES: Final[tuple[str, ...]] = (
    "_PATH",
    "_DIR",
    "_HOME",
    "_PREFIX",
)

# Suggestions for the "Steam Client Wrapper" field (Settings > Steam Options).
# The field accepts leading ``VAR=value`` assignments — injected into the Steam
# client process and inherited by every game it launches — followed by an
# optional wrapper command. Curation is deliberately narrow: only variables
# acting on the Steam client itself or mainstream game-side options, excluding
# debug/diagnostic and one-shot troubleshooting variables.
# See docs/steam_client_wrapper_autocomplete_plan.md for the full rationale.
STEAM_CLIENT_WRAPPER_ENV_VARS: Final[tuple[str, ...]] = tuple(
    sorted(
        {
            # Steam client itself
            "AUDIODEV",
            "GDK_BACKEND",
            "LANG",
            "LC_ALL",
            "LD_PRELOAD",
            "MANGOHUD",
            "MANGOHUD_CONFIG",
            "MANGOHUD_CONFIGFILE",
            "MANGOHUD_DLSYM",
            "PROTON_LOG",
            "PULSE_LATENCY_MSEC",
            "QT_QPA_PLATFORM",
            "SDL_AUDIODRIVER",
            "SDL_VIDEODRIVER",
            "STEAM_FORCE_DESKTOPUI_SCALING",
            "SteamDeck",
            # Game-side mainstream options (inherited by every Steam game)
            "DXVK_CONFIG_FILE",
            "DXVK_FILTER_DEVICE_NAME",
            "DXVK_FRAME_RATE",
            "DXVK_HUD",
            "DXVK_STATE_CACHE",
            "DXVK_STATE_CACHE_PATH",
            "ENABLE_HDR_WSI",
            "ENABLE_VKBASALT",
            "GAMEMODE_AUTO_SUSPEND",
            "GAMEMODE_PRIORITY",
            "HOST_LC_ALL",
            "MESA_SHADER_CACHE_DIR",
            "MESA_SHADER_CACHE_MAX_SIZE",
            "PROTON_DISABLE_NVAPI",
            "PROTON_DLSS_UPGRADE",
            "PROTON_DXVK_LOWLATENCY",
            "PROTON_ENABLE_HDR",
            "PROTON_ENABLE_WAYLAND",
            "PROTON_FORCE_LARGE_ADDRESS_AWARE",
            "PROTON_FSR4_UPGRADE",
            "PROTON_HIDE_NVIDIA_GPU",
            "PROTON_LOCAL_SHADER_CACHE",
            "PROTON_MLFG_UPGRADE",
            "PROTON_NO_FSYNC",
            "PROTON_NO_NTSYNC",
            "PROTON_USE_NTSYNC",
            "PROTON_XESS_UPGRADE",
            "WINE_DISABLE_FAST_SYNC",
            "WINE_ENABLE_IPV6",
            "WINE_FULLSCREEN_FSR",
            "WINE_FULLSCREEN_INTEGER_SCALING",
            "WINEESYNC",
            "WINEFSYNC",
            "XMODIFIERS",
            "GTK_IM_MODULE",
            "QT_IM_MODULE",
        }
    )
)

# Wrapper commands offered at the start of the "Steam Client Wrapper" field,
# i.e. tokens that are not ``VAR=value`` assignments.
STEAM_CLIENT_WRAPPER_COMMANDS: Final[tuple[str, ...]] = (
    "gamemoderun",
    "gamescope",
    "mangohud",
    "optirun",
    "primusrun",
)
