#!/bin/bash

# =============================================================================
# Enhanced Full Run Log Script for DayZQt
# =============================================================================
# This script captures comprehensive logs for debugging and analysis purposes
# Usage: ./scripts/full_log/make_full_run_log.sh [options]
# =============================================================================

set -euo pipefail

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$(dirname "$SCRIPT_DIR")")"
LOG_DIR="$PROJECT_DIR/logs"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
LOG_FILE="$LOG_DIR/full_run_$TIMESTAMP.log"
TEMP_LOG="$LOG_DIR/temp_run.log"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Create logs directory if it doesn't exist
mkdir -p "$LOG_DIR"

# Function to print colored output
print_status() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

# Internal timestamp function (replaces 'ts' dependency)
add_timestamp() {
    while IFS= read -r line; do
        echo "$(date '+%Y-%m-%d %H:%M:%S') $line"
    done
}

# Function to show usage
show_usage() {
    cat << EOF
Usage: $0 [OPTIONS]

OPTIONS:
    -h, --help          Show this help message
    -c, --clean        Clean old logs before running
    -a, --analyze      Analyze log after capture (requires -r)
    -r, --run          Run the application and capture logs
    -v, --verbose      Verbose output during capture
    -t, --timestamp     Add timestamp to each log line
    -f, --filter       Filter logs by pattern (requires -a)
    -s, --stats        Show log statistics (requires -a)

EXAMPLES:
    $0 -r                    # Run and capture logs
    $0 -r -c -v          # Run with clean start and verbose output
    $0 -a -f "ERROR"     # Analyze logs and filter for errors
    $0 -s                  # Show log statistics

EOF
}

# Function to clean old logs
clean_logs() {
    print_status "Cleaning old logs..."
    find "$LOG_DIR" -name "full_run_*.log" -mtime +7 -delete 2>/dev/null || true
    find "$LOG_DIR" -name "temp_run.log" -delete 2>/dev/null || true
    print_status "Old logs cleaned"
}

# Function to detect Python interpreter
get_python_interpreter() {
    if [[ -f "$PROJECT_DIR/.venv/bin/python" ]]; then
        echo "$PROJECT_DIR/.venv/bin/python"
    elif command -v python3 &> /dev/null; then
        echo "python3"
    else
        echo "python"
    fi
}

# Function to run the application and capture logs
run_application() {
    local verbose_flag=""
    local python_cmd=$(get_python_interpreter)
    
    if [[ "$VERBOSE" == "true" ]]; then
        verbose_flag="-v"
        print_status "Running with verbose output..."
    fi
    
    print_status "Using Python interpreter: $python_cmd"
    print_status "Starting DayZQt with log capture..."
    print_status "Log file: $LOG_FILE"
    
    # Change to project directory and run
    cd "$PROJECT_DIR"
    
    # Run the application with log capture
    if [[ "$TIMESTAMP" == "true" ]]; then
        print_status "Adding timestamps to logs..."
        if $python_cmd main.py $verbose_flag 2>&1 | add_timestamp | tee "$LOG_FILE"; then
            print_status "Application completed successfully"
        else
            print_error "Application failed with exit code: $?"
        fi
    else
        if $python_cmd main.py $verbose_flag 2>&1 | tee "$LOG_FILE"; then
            print_status "Application completed successfully"
        else
            print_error "Application failed with exit code: $?"
        fi
    fi
}

# Function to analyze logs
analyze_logs() {
    # Find the most recent log file if none specified
    if [[ ! -f "$LOG_FILE" ]]; then
        print_status "Log file not found: $LOG_FILE"
        print_status "Looking for most recent log file..."
        
        # Find the most recent log file
        local recent_log=$(find "$LOG_DIR" -name "full_run_*.log" -type f -printf '%T@ %p\n' | sort -n | tail -1 | cut -d' ' -f2-)
        
        if [[ -n "$recent_log" && -f "$recent_log" ]]; then
            LOG_FILE="$recent_log"
            print_status "Found recent log: $LOG_FILE"
        else
            print_error "No log files found in $LOG_DIR"
            return 1
        fi
    fi
    
    print_status "Analyzing log file: $LOG_FILE"
    
    # Basic statistics
    local total_lines=$(wc -l < "$LOG_FILE" | awk '{print $1}')
    local error_count=$(grep -c "ERROR" "$LOG_FILE" 2>/dev/null || echo "0")
    local warning_count=$(grep -c "WARNING" "$LOG_FILE" 2>/dev/null || echo "0")
    local info_count=$(grep -c "INFO" "$LOG_FILE" 2>/dev/null || echo "0")
    local debug_count=$(grep -c "DEBUG" "$LOG_FILE" 2>/dev/null || echo "0")
    
    echo -e "\n${BLUE}=== LOG STATISTICS ====${NC}"
    echo -e "Total lines: ${GREEN}$total_lines${NC}"
    echo -e "ERROR entries: ${RED}$error_count${NC}"
    echo -e "WARNING entries: ${YELLOW}$warning_count${NC}"
    echo -e "INFO entries: ${GREEN}$info_count${NC}"
    echo -e "DEBUG entries: ${BLUE}$debug_count${NC}"
    
    # Filter logs if pattern provided
    if [[ -n "$FILTER_PATTERN" ]]; then
        echo -e "\n${BLUE}=== FILTERED LOGS (pattern: $FILTER_PATTERN) ====${NC}"
        grep --color=always "$FILTER_PATTERN" "$LOG_FILE" | head -50
    fi
    
    # Performance analysis
    if grep -q "Successfully processed.*mods.*optimizations" "$LOG_FILE"; then
        echo -e "\n${GREEN}✅ Optimizations detected and working correctly${NC}"
    fi
    
    if grep -q "Cache hits.*API fetches needed: 0" "$LOG_FILE"; then
        echo -e "\n${GREEN}✅ Cache performance: 100% hit rate${NC}"
    fi
    
    # Error analysis
    if [[ "$error_count" -gt 0 ]]; then
        echo -e "\n${RED}=== ERROR ANALYSIS ====${NC}"
        grep "ERROR" "$LOG_FILE" | head -10 | while read -r line; do
            echo -e "${RED}$line${NC}"
        done
    fi
}

# Function to show log statistics
show_stats() {
    analyze_logs
}

# Default values
CLEAN_LOGS=false
RUN_APP=false
ANALYZE=false
VERBOSE=false
TIMESTAMP=false
FILTER_PATTERN=""

# Parse command line arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        -h|--help)
            show_usage
            exit 0
            ;;
        -c|--clean)
            CLEAN_LOGS=true
            shift
            ;;
        -r|--run)
            RUN_APP=true
            shift
            ;;
        -a|--analyze)
            ANALYZE=true
            shift
            ;;
        -v|--verbose)
            VERBOSE=true
            shift
            ;;
        -t|--timestamp)
            TIMESTAMP=true
            shift
            ;;
        -f|--filter)
            FILTER_PATTERN="$2"
            shift 2
            ;;
        -s|--stats)
            ANALYZE=true
            shift
            ;;
        *)
            print_error "Unknown option: $1"
            show_usage
            exit 1
            ;;
    esac
done

# Main execution logic
if [[ "$CLEAN_LOGS" == "true" ]]; then
    clean_logs
fi

if [[ "$RUN_APP" == "true" ]]; then
    run_application
fi

if [[ "$ANALYZE" == "true" ]]; then
    analyze_logs
fi

# If no arguments provided, show usage
if [[ $# -eq 0 ]]; then
    show_usage
fi
