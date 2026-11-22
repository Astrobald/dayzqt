"""Utils Package - Application Utilities.

Utility functions and helper classes for DayZQt.
Includes logging, geolocation, file operations, async helpers, and common utilities.

Modules:
    async_helpers: Safe async task creation utilities.
    async_signals: Asynchronous signal/slot system.
    cache_exceptions: Cache-specific exception hierarchy.
    callback_signal: Qt-free signal-like callback registry.
    cancellation: CancellationToken for task cancellation.
    dayz_log_cleaner: DayZ client log cleanup helpers.
    display_detection: Wayland/X11 session detection.
    error_handler: Fire-and-forget error handling decorators.
    exceptions: Base exceptions for the application.
    file_utils: Atomic file writing utilities.
    game_app_id: Game AppID resolution.
    game_environment_builder: Game environment variable builder.
    global_excepthook: Global exception hooks (sys/threading/asyncio).
    gps_utils: GPS distance calculations.
    maxmind_lookup: MaxMind IP geolocation lookup.
    messages: Centralized message constants.
    mod_id_rules: Canonical Steam Workshop mod ID rules.
    process_name: Cross-platform process name setting.
    progress_tracker: Progress tracking utilities.
    retry: Async retry with exponential backoff.
    safe_logging: Secure error logging utilities.
    signal_manager: Background worker signal registry.
    thread_safe_flag: Atomic boolean for thread-safe guards.
    vdf_parser: Valve Data Format parser for Steam files.

Note:
    Lazy imports used to avoid circular dependencies.

"""
