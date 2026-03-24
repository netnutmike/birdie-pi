#!/usr/bin/env bash
# =============================================================================
# BirdNET Modular System — Installation Script
# =============================================================================
# Installs and configures the BirdNET Modular System on Raspberry Pi / Linux.
#
# Requirements: 23.1, 23.2, 23.3, 23.4, 23.5, 23.6
#
# Usage:
#   curl -sSL https://raw.githubusercontent.com/.../install.sh | bash
#   — or —
#   chmod +x scripts/install.sh && ./scripts/install.sh
#
# Safe to run multiple times (idempotent).
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# Colors & helpers
# ---------------------------------------------------------------------------
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m' # No Color

info()    { echo -e "${BLUE}ℹ${NC}  $*"; }
success() { echo -e "${GREEN}✔${NC}  $*"; }
warn()    { echo -e "${YELLOW}⚠${NC}  $*"; }
error()   { echo -e "${RED}✖${NC}  $*" >&2; }
step()    { echo -e "\n${BOLD}${CYAN}▶ $*${NC}"; }
banner()  {
  echo -e "${GREEN}"
  echo "  ____  _         _ _   _ _____ _____"
  echo " | __ )(_)_ __ __| | \\ | | ____|_   _|"
  echo " |  _ \\| | '__/ _\` |  \\| |  _|   | |"
  echo " | |_) | | | | (_| | |\\  | |___  | |"
  echo " |____/|_|_|  \\__,_|_| \\_|_____| |_|"
  echo ""
  echo "  Modular Bird Detection System"
  echo -e "${NC}"
}

# ---------------------------------------------------------------------------
# Resolve project root (works whether run from repo root or scripts/)
# ---------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "${SCRIPT_DIR}/../docker-compose.yml" ]]; then
  PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
elif [[ -f "${SCRIPT_DIR}/docker-compose.yml" ]]; then
  PROJECT_ROOT="${SCRIPT_DIR}"
else
  error "Cannot locate docker-compose.yml. Run this script from the project root or scripts/ directory."
  exit 1
fi

ENV_FILE="${PROJECT_ROOT}/.env"
CONFIG_DIR="${PROJECT_ROOT}/config"

# ---------------------------------------------------------------------------
# 1. Platform check
# ---------------------------------------------------------------------------
check_platform() {
  step "Checking platform"

  if [[ "$(uname -s)" != "Linux" ]]; then
    error "This installer supports Linux only (detected: $(uname -s))."
    error "On macOS or Windows, use Docker Desktop and run: docker compose up -d"
    exit 1
  fi

  ARCH="$(uname -m)"
  if [[ "${ARCH}" == "aarch64" || "${ARCH}" == "armv7l" ]]; then
    info "Detected ARM architecture (${ARCH}) — likely Raspberry Pi."
  elif [[ "${ARCH}" == "x86_64" ]]; then
    info "Detected x86_64 architecture."
  else
    warn "Unrecognised architecture: ${ARCH}. Proceeding anyway."
  fi

  # Best-effort Raspberry Pi detection
  if [[ -f /proc/device-tree/model ]]; then
    MODEL="$(tr -d '\0' < /proc/device-tree/model)"
    info "Hardware: ${MODEL}"
  fi

  success "Platform OK — Linux ${ARCH}"
}

# ---------------------------------------------------------------------------
# 2. Dependency checks
# ---------------------------------------------------------------------------
command_exists() { command -v "$1" &>/dev/null; }

check_dependencies() {
  step "Checking dependencies"

  # curl is needed for Docker install
  if ! command_exists curl; then
    info "Installing curl …"
    sudo apt-get update -qq && sudo apt-get install -y -qq curl
  fi
  success "curl available"

  # git (optional but useful)
  if ! command_exists git; then
    warn "git is not installed. You can install it later with: sudo apt-get install git"
  else
    success "git available"
  fi
}

# ---------------------------------------------------------------------------
# 3. Docker & Docker Compose
# ---------------------------------------------------------------------------
install_docker() {
  step "Checking Docker"

  if command_exists docker; then
    DOCKER_VERSION="$(docker --version)"
    success "Docker already installed — ${DOCKER_VERSION}"
  else
    info "Docker not found. Installing via official convenience script …"
    curl -fsSL https://get.docker.com | sudo sh
    success "Docker installed"
  fi

  # Ensure current user is in the docker group (avoids sudo for docker commands)
  if ! groups "${USER}" | grep -q '\bdocker\b'; then
    info "Adding ${USER} to the docker group …"
    sudo usermod -aG docker "${USER}"
    warn "You may need to log out and back in for group changes to take effect."
    warn "If docker commands fail below, re-run this script after logging back in."
  fi

  # Enable and start Docker daemon
  if command_exists systemctl; then
    sudo systemctl enable docker --now 2>/dev/null || true
  fi

  # Docker Compose plugin (v2)
  if docker compose version &>/dev/null; then
    COMPOSE_VERSION="$(docker compose version --short 2>/dev/null || echo 'unknown')"
    success "Docker Compose plugin available — v${COMPOSE_VERSION}"
  else
    info "Installing Docker Compose plugin …"
    sudo apt-get update -qq && sudo apt-get install -y -qq docker-compose-plugin
    if docker compose version &>/dev/null; then
      success "Docker Compose plugin installed"
    else
      error "Failed to install Docker Compose plugin."
      error "Try: sudo apt-get install docker-compose-plugin"
      exit 1
    fi
  fi
}

# ---------------------------------------------------------------------------
# 4. Prompt for configuration values
# ---------------------------------------------------------------------------
prompt_value() {
  local var_name="$1"
  local prompt_text="$2"
  local default_value="${3:-}"
  local is_secret="${4:-false}"
  local value

  if [[ -n "${default_value}" ]]; then
    prompt_text="${prompt_text} [${default_value}]"
  fi

  if [[ "${is_secret}" == "true" ]]; then
    echo -en "${CYAN}?${NC} ${prompt_text}: "
    read -rs value
    echo ""
  else
    echo -en "${CYAN}?${NC} ${prompt_text}: "
    read -r value
  fi

  value="${value:-${default_value}}"
  eval "${var_name}=\"${value}\""
}

generate_secret() {
  # Generate a random string suitable for passwords / JWT secrets
  openssl rand -base64 24 2>/dev/null || head -c 32 /dev/urandom | base64 | tr -d '=/+' | head -c 32
}

prompt_configuration() {
  step "Configuration"

  # If .env already exists, offer to keep it
  if [[ -f "${ENV_FILE}" ]]; then
    warn "Existing .env file found at ${ENV_FILE}"
    echo -en "${CYAN}?${NC} Overwrite existing configuration? (y/N): "
    read -r overwrite
    if [[ "${overwrite}" != "y" && "${overwrite}" != "Y" ]]; then
      info "Keeping existing configuration."
      return 0
    fi
  fi

  info "We'll ask a few questions to set up your system."
  info "Press Enter to accept the default value shown in brackets.\n"

  # --- Database ---
  prompt_value CFG_POSTGRES_DB       "PostgreSQL database name"       "birdnet"
  prompt_value CFG_POSTGRES_USER     "PostgreSQL user"                "birdnet"

  local default_pg_pass
  default_pg_pass="$(generate_secret)"
  prompt_value CFG_POSTGRES_PASSWORD "PostgreSQL password"            "${default_pg_pass}" true

  # --- Redis ---
  prompt_value CFG_REDIS_PASSWORD    "Redis password (leave empty to disable)" "" true

  # --- JWT ---
  local default_jwt
  default_jwt="$(generate_secret)"
  prompt_value CFG_JWT_SECRET        "JWT signing secret"             "${default_jwt}" true

  # --- Listener ---
  prompt_value CFG_LISTENER_ID       "Listener identifier"            "listener-01"
  prompt_value CFG_LISTENER_LOCATION "Listener location name"         "backyard"
  prompt_value CFG_SAMPLE_RATE       "Audio sample rate (Hz)"         "48000"
  prompt_value CFG_CHANNELS          "Audio channels (1=mono, 2=stereo)" "1"
  prompt_value CFG_CHUNK_DURATION    "Audio chunk duration (seconds)" "3"

  # --- Decoder ---
  prompt_value CFG_CONFIDENCE        "Minimum confidence threshold (0.0–1.0)" "0.7"
  prompt_value CFG_DECODER_WORKERS   "Decoder worker threads"         "2"

  # --- Web ---
  prompt_value CFG_WEB_PORT          "Web UI port"                    "80"

  # --- Optional integrations ---
  echo ""
  info "Optional integrations (press Enter to skip):"
  prompt_value CFG_BIRDWEATHER_KEY   "BirdWeather API key"            ""
  prompt_value CFG_BIRDWEATHER_SID   "BirdWeather station ID"         ""
  prompt_value CFG_EBIRD_KEY         "eBird API key"                  ""

  success "Configuration complete"
}

# ---------------------------------------------------------------------------
# 5. Generate .env file
# ---------------------------------------------------------------------------
generate_env_file() {
  step "Generating .env file"

  # Only write if we collected values (prompt_configuration didn't skip)
  if [[ -z "${CFG_POSTGRES_DB:-}" ]]; then
    info ".env generation skipped (using existing file)."
    return 0
  fi

  cat > "${ENV_FILE}" <<EOF
# =============================================================================
# BirdNET Modular System — Generated Configuration
# Generated on $(date -u +"%Y-%m-%dT%H:%M:%SZ") by install.sh
# =============================================================================

# PostgreSQL
POSTGRES_DB=${CFG_POSTGRES_DB}
POSTGRES_USER=${CFG_POSTGRES_USER}
POSTGRES_PASSWORD=${CFG_POSTGRES_PASSWORD}

# Redis
REDIS_PASSWORD=${CFG_REDIS_PASSWORD}

# JWT
JWT_SECRET=${CFG_JWT_SECRET}

# Listener
LISTENER_ID=${CFG_LISTENER_ID}
LISTENER_LOCATION=${CFG_LISTENER_LOCATION}
SAMPLE_RATE=${CFG_SAMPLE_RATE}
CHANNELS=${CFG_CHANNELS}
CHUNK_DURATION=${CFG_CHUNK_DURATION}

# Decoder
CONFIDENCE_THRESHOLD=${CFG_CONFIDENCE}
DECODER_MAX_WORKERS=${CFG_DECODER_WORKERS}

# Web
WEB_PORT=${CFG_WEB_PORT}
API_BASE_URL=/api
WS_BASE_URL=
CORS_ORIGINS=http://localhost

# BirdWeather (optional)
BIRDWEATHER_API_KEY=${CFG_BIRDWEATHER_KEY}
BIRDWEATHER_STATION_ID=${CFG_BIRDWEATHER_SID}

# eBird (optional)
EBIRD_API_KEY=${CFG_EBIRD_KEY}
EOF

  chmod 600 "${ENV_FILE}"
  success ".env written to ${ENV_FILE}"
}

# ---------------------------------------------------------------------------
# 6. Copy example config files
# ---------------------------------------------------------------------------
copy_config_files() {
  step "Setting up configuration files"

  local examples=(
    "api-config.example.yaml:api-config.yaml"
    "decoder-config.example.yaml:decoder-config.yaml"
    "listener-config.example.yaml:listener-config.yaml"
  )

  for mapping in "${examples[@]}"; do
    local src="${mapping%%:*}"
    local dst="${mapping##*:}"
    local src_path="${CONFIG_DIR}/${src}"
    local dst_path="${CONFIG_DIR}/${dst}"

    if [[ ! -f "${src_path}" ]]; then
      warn "Example config not found: ${src_path} — skipping."
      continue
    fi

    if [[ -f "${dst_path}" ]]; then
      info "${dst} already exists — keeping existing file."
    else
      cp "${src_path}" "${dst_path}"
      success "Created ${dst} from ${src}"
    fi
  done

  # Ensure mosquitto.conf exists
  if [[ ! -f "${CONFIG_DIR}/mosquitto.conf" ]]; then
    warn "mosquitto.conf not found in config/ — MQTT broker may not start correctly."
  else
    success "mosquitto.conf present"
  fi
}

# ---------------------------------------------------------------------------
# 7. Pull Docker images
# ---------------------------------------------------------------------------
pull_images() {
  step "Pulling Docker images"

  info "This may take several minutes on first run …"

  # Use sudo if user isn't in docker group yet in this session
  local DOCKER_CMD="docker"
  if ! docker info &>/dev/null 2>&1; then
    DOCKER_CMD="sudo docker"
  fi

  ${DOCKER_CMD} compose -f "${PROJECT_ROOT}/docker-compose.yml" \
    --env-file "${ENV_FILE}" \
    pull --ignore-buildable 2>/dev/null || \
  ${DOCKER_CMD} compose -f "${PROJECT_ROOT}/docker-compose.yml" \
    --env-file "${ENV_FILE}" \
    pull 2>/dev/null || true

  success "Image pull complete (services with local builds will be built next)"
}

# ---------------------------------------------------------------------------
# 8. Build & start services
# ---------------------------------------------------------------------------
start_services() {
  step "Starting services"

  local DOCKER_CMD="docker"
  if ! docker info &>/dev/null 2>&1; then
    DOCKER_CMD="sudo docker"
  fi

  ${DOCKER_CMD} compose -f "${PROJECT_ROOT}/docker-compose.yml" \
    --env-file "${ENV_FILE}" \
    up -d --build

  success "Services started"
}

# ---------------------------------------------------------------------------
# 9. Summary
# ---------------------------------------------------------------------------
show_summary() {
  step "Installation complete!"

  local DOCKER_CMD="docker"
  if ! docker info &>/dev/null 2>&1; then
    DOCKER_CMD="sudo docker"
  fi

  echo ""
  info "Running services:"
  ${DOCKER_CMD} compose -f "${PROJECT_ROOT}/docker-compose.yml" \
    --env-file "${ENV_FILE}" \
    ps --format "table {{.Name}}\t{{.Status}}\t{{.Ports}}" 2>/dev/null || \
  ${DOCKER_CMD} compose -f "${PROJECT_ROOT}/docker-compose.yml" \
    --env-file "${ENV_FILE}" \
    ps

  local web_port="${CFG_WEB_PORT:-80}"
  # Try to read from existing .env if we didn't prompt
  if [[ -z "${CFG_WEB_PORT:-}" && -f "${ENV_FILE}" ]]; then
    web_port="$(grep -E '^WEB_PORT=' "${ENV_FILE}" | cut -d= -f2 || echo '80')"
    web_port="${web_port:-80}"
  fi

  local ip_addr
  ip_addr="$(hostname -I 2>/dev/null | awk '{print $1}')" || ip_addr="localhost"

  echo ""
  echo -e "${GREEN}${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
  echo -e "${GREEN}${BOLD}  BirdNET is ready!${NC}"
  echo -e "${GREEN}${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
  echo ""
  echo -e "  ${BOLD}Web UI:${NC}      http://${ip_addr}:${web_port}"
  echo -e "  ${BOLD}API Docs:${NC}    http://${ip_addr}:${web_port}/api/docs"
  echo -e "  ${BOLD}Config:${NC}      ${ENV_FILE}"
  echo -e "  ${BOLD}Logs:${NC}        docker compose logs -f"
  echo ""
  echo -e "  Manage services:"
  echo -e "    ${CYAN}docker compose stop${NC}       — stop all services"
  echo -e "    ${CYAN}docker compose start${NC}      — start all services"
  echo -e "    ${CYAN}docker compose down${NC}       — stop and remove containers"
  echo -e "    ${CYAN}docker compose logs -f${NC}    — follow logs"
  echo ""
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
main() {
  banner
  check_platform
  check_dependencies
  install_docker
  prompt_configuration
  generate_env_file
  copy_config_files
  pull_images
  start_services
  show_summary
}

main "$@"
