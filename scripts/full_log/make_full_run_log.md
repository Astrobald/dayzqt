# Enhanced Log Capture Scripts

This directory contains enhanced scripts for capturing and analyzing DayZQt logs.

## Scripts

### `make_full_run_log.sh` - Enhanced Log Capture Script

A comprehensive bash script for capturing, analyzing, and managing DayZQt logs with advanced features.

#### Features:
- **Colored output** for better readability
- **Multiple log options** (verbose, timestamps)
- **Log analysis** with statistics and filtering
- **Performance monitoring** (optimizations detection)
- **Error analysis** and highlighting
- **Automatic cleanup** of old logs
- **Help system** with examples

#### Usage Examples:

```bash
# Basic run with log capture
./scripts/full_log/make_full_run_log.sh -r

# Run with verbose output and timestamps
./scripts/full_log/make_full_run_log.sh -r -v -t

# Clean old logs before running
./scripts/full_log/make_full_run_log.sh -r -c

# Analyze logs after capture
./scripts/full_log/make_full_run_log.sh -a

# Filter logs for specific patterns
./scripts/full_log/make_full_run_log.sh -a -f "ERROR"
./scripts/full_log/make_full_run_log.sh -a -f "Successfully processed"

# Show log statistics
./scripts/full_log/make_full_run_log.sh -s

# Show help
./scripts/full_log/make_full_run_log.sh --help
```

#### Options:
- `-h, --help` : Show help message
- `-c, --clean` : Clean old logs before running
- `-r, --run` : Run the application and capture logs
- `-a, --analyze` : Analyze log after capture
- `-v, --verbose` : Verbose output during capture
- `-t, --timestamp` : Add timestamp to each log line
- `-f, --filter` : Filter logs by pattern (requires -a)
- `-s, --stats` : Show log statistics (requires -a)

### `make_full_run_log_aliases.sh` - Quick Command Aliases

Generates bash alias lines with paths resolved on this machine.
Append them to your shell rc file to install:

```bash
./scripts/full_log/make_full_run_log_aliases.sh >> ~/.bashrc && source ~/.bashrc

# Available aliases:
dayz-run           # Quick run with log capture
dayz-run-verbose  # Run with verbose logging
dayz-run-timestamp # Run with timestamps
dayz-analyze       # Analyze logs
dayz-errors         # Show only errors
dayz-stats          # Show log statistics
```

#### Log Analysis Features:

The enhanced script provides intelligent log analysis:

1. **Statistics Summary**:
   - Total lines, errors, warnings, info, debug counts
   - Color-coded output for easy reading

2. **Performance Monitoring**:
   - Detects optimization effectiveness
   - Cache performance analysis
   - Success rate tracking

3. **Error Analysis**:
   - Highlights error patterns
   - Shows first 10 errors with red formatting
   - Pattern matching for specific issues

4. **Filtering Capabilities**:
   - Filter by any pattern (ERROR, WARNING, specific text)
   - Color-coded filtered output
   - Limited to 50 lines for readability

## Benefits Over Original Script

1. **Better Organization**: Logs stored in timestamped files in dedicated `logs/` directory
2. **Enhanced Analysis**: Automatic detection of performance issues and optimization effectiveness
3. **Flexible Options**: Multiple capture modes and analysis options
4. **Error Prevention**: Better error handling and validation
5. **User Experience**: Colored output, helpful messages, and quick aliases

## Usage Workflow

1. **For Development**: Use `dayz-run-verbose` to capture detailed logs
2. **For Testing**: Use `dayz-run` then `dayz-analyze` to review results
3. **For Bug Reports**: Use `dayz-errors` to quickly identify issues
4. **For Performance**: Check optimization effectiveness with built-in analysis

## Integration with Makefile

You can integrate this with your Makefile:

```makefile
# Add to your Makefile
log-run:
	./scripts/full_log/make_full_run_log.sh -r

log-analyze:
	./scripts/full_log/make_full_run_log.sh -a

log-clean:
	./scripts/full_log/make_full_run_log.sh -c
```

This enhanced logging system provides comprehensive debugging and analysis capabilities for the DayZQt development workflow.
