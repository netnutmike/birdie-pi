#!/usr/bin/env bash
# =============================================================================
# BirdNET Modular System — Uninstall Script
# =============================================================================
# Cleanly removes the BirdNET Modular System: stops services, removes
# containers, images, volumes, and configuration files.
#
# Requirements: 23.7
#
# Usage:
#   chmod +x scripts/uninstall.sh && ./scripts/uninstall.sh
#
# =============================================================================

set -e

# ---------------------------------------------------------------------------
# Colors & helpers (matching install.sh style)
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
  echo -e "${RED}"
  echo "  ____  _         _ _   _ _____ _____"
  echo " | __ )(_)_ __ __| | \\ | | ____|_   _|"
  echo " |  _ \\| | '__/ _\` |  \\| |  _|   | |"
  echo " | |_) | | | | (_| | |\\  | |___  | |"
  echo " |____/|_|_|  \\__,_|_| \\_|_____| |_|"
  echo ""
  echo "  Uninstaller"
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

COMPOSE_FILE="${PROJECT_ROOT}/docker-compose.yml"
ENV_FILE="${PROJECT_ROOT}/.env"
CONFIG_DIR="${PROJECT_ROOT}/config"

# Track what was removed for the summary
REMOVED_CONTAINERS=false
REMOVED_VOLUMES=false
REMOVED_IMAGES=false
REMOVED_ENV=false
REMOVED_CONFIGS=false

# ---------------------------------------------------------------------------
# Determine usable docker command
# ---------------------------------------------------------------------------
DOCKER_CMD="docker"
if ! docker info &>/dev/null 2>&1; then
  DOCKER_CMD="sudo docker"
fi

# ---------------------------------------------------------------------------
# Prompt helper — returns 0 (yes) or 1 (no)
# ---------------------------------------------------------------------------
confirm() {
  local prompt="$1"
  local default="${2:-n}"
  local yn

  if [[ "${default}" == "y" ]]; then
    echo -en "${CYAN}?${NC} ${prompt} [Y/n]: "
  else
    echo -en "${CYAN}?${NC} ${prompt} [y/N]: "
  fi
  read -r yn
  yn="${yn:-${default}}"

  case "${yn}" in
    [yY]|[yY][eE][sS]) return 0 ;;
    *) return 1 ;;
  esac
}

# ---------------------------------------------------------------------------
# 1. Stop all services and remove containers
# ---------------------------------------------------------------------------
stop_services() {
  step "Stopping BirdNET services"

  if [[ ! -f "${COMPOSE_FILE}" ]]; then
    warn "docker-compose.yml not found — skipping service stop."
    return 0
  fi

  local compose_args=(-f "${COMPOSE_FILE}")
  if [[ -f "${ENV_FILE}" ]]; then
    compose_args+=(--env-file "${ENV_FILE}")
  fi

  # Check if any containers are running
  if ${DOCKER_CMD} compose "${compose_args[@]}" ps --quiet 2>/dev/null | grep -q .; then
    info "Stopping and removing containers …"
    ${DOCKER_CMD} compose "${compose_args[@]}" down 2>/dev/null || true
    REMOVED_CONTAINERS=true
    success "Containers stopped and removed"
  else
    info "No running BirdNET containers found."
    # Still run down to clean up any stopped containers / networks
    ${DOCKER_CMD} compose "${compose_args[@]}" down 2>/dev/null || true
    REMOVED_CONTAINERS=true
    success "Cleaned up containers and networks"
  fi
}

# ---------------------------------------------------------------------------
# 2. Optionally remove data volumes (destructive)
# ---------------------------------------------------------------------------
remove_volumes() {
  step "Data volumes"

  echo ""
  warn "Removing data volumes will ${BOLD}permanently delete${NC}${YELLOW} all stored data:${NC}"
  echo -e "    • PostgreSQL database (detections, species, users)"
  echo -e "    • Redis cache"
  echo -e "    • Audio clips and spectrograms"
  echo -e "    • BirdNET model cache"
  echo -e "    • Mosquitto MQTT data"
  echo ""

  if confirm "Remove all data volumes? (This cannot be undone)"; then
    local compose_args=(-f "${COMPOSE_FILE}")
    if [[ -f "${ENV_FILE}" ]]; then
      compose_args+=(--env-file "${ENV_FILE}")
    fi

    info "Removing volumes …"
    ${DOCKER_CMD} compose "${compose_args[@]}" down -v 2>/dev/null || true
    REMOVED_VOLUMES=true
    success "Data volumes removed"
  else
    info "Keeping data volumes."
  fi
}

# ---------------------------------------------------------------------------
# 3. Optionally remove Docker images
# ---------------------------------------------------------------------------
remove_images() {
  step "Docker images"

  if confirm "Remove BirdNET Docker images?"; then
    local compose_args=(-f "${COMPOSE_FILE}")
    if [[ -f "${ENV_FILE}" ]]; then
      compose_args+=(--env-file "${ENV_FILE}")
    fi

    info "Removing images …"
    ${DOCKER_CMD} compose "${compose_args[@]}" down --rmi all 2>/dev/null || true
    REMOVED_IMAGES=true
    success "Docker images removed"
  else
    info "Keeping Docker images."
  fi
}

# ---------------------------------------------------------------------------
# 4. Optionally clean up configuration files
# ---------------------------------------------------------------------------
remove_config_files() {
  step "Configuration files"

  local has_config=false

  if [[ -f "${ENV_FILE}" ]]; then
    has_config=true
  fi

  # Check for generated config files (not the .example ones)
  local generated_configs=()
  for cfg in "${CONFIG_DIR}/api-config.yaml" \
             "${CONFIG_DIR}/decoder-config.yaml" \
             "${CONFIG_DIR}/listener-config.yaml"; do
    if [[ -f "${cfg}" ]]; then
      generated_configs+=("${cfg}")
      has_config=true
    fi
  done

  if [[ "${has_config}" == "false" ]]; then
    info "No configuration files to clean up."
    return 0
  fi

  echo ""
  info "The following configuration files were found:"
  if [[ -f "${ENV_FILE}" ]]; then
    echo -e "    • ${ENV_FILE}"
  fi
  for cfg in "${generated_configs[@]}"; do
    echo -e "    • ${cfg}"
  done
  echo ""

  if confirm "Remove configuration files?"; then
    if [[ -f "${ENV_FILE}" ]]; then
      rm -f "${ENV_FILE}"
      info "Removed ${ENV_FILE}"
    fi

    for cfg in "${generated_configs[@]}"; do
      rm -f "${cfg}"
      info "Removed ${cfg}"
    done

    REMOVED_ENV=true
    REMOVED_CONFIGS=true
    success "Configuration files removed"
  else
    info "Keeping configuration files."
  fi
}

# ---------------------------------------------------------------------------
# 5. Summary
# ---------------------------------------------------------------------------
show_summary() {
  step "Uninstall summary"

  echo ""
  echo -e "${BOLD}${RED}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
  echo -e "${BOLD}  BirdNET Uninstall Complete${NC}"
  echo -e "${BOLD}${RED}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
  echo ""

  if [[ "${REMOVED_CONTAINERS}" == "true" ]]; then
    echo -e "  ${GREEN}✔${NC}  Containers and networks removed"
  fi

  if [[ "${REMOVED_VOLUMES}" == "true" ]]; then
    echo -e "  ${GREEN}✔${NC}  Data volumes removed"
  else
    echo -e "  ${YELLOW}—${NC}  Data volumes kept"
  fi

  if [[ "${REMOVED_IMAGES}" == "true" ]]; then
    echo -e "  ${GREEN}✔${NC}  Docker images removed"
  else
    echo -e "  ${YELLOW}—${NC}  Docker images kept"
  fi

  if [[ "${REMOVED_ENV}" == "true" || "${REMOVED_CONFIGS}" == "true" ]]; then
    echo -e "  ${GREEN}✔${NC}  Configuration files removed"
  else
    echo -e "  ${YELLOW}—${NC}  Configuration files kept"
  fi

  echo ""

  if [[ "${REMOVED_VOLUMES}" == "false" ]]; then
    info "Data volumes are still on disk. To remove them later, run:"
    echo -e "    ${CYAN}docker volume ls${NC}  — list volumes"
    echo -e "    ${CYAN}docker volume prune${NC}  — remove unused volumes"
    echo ""
  fi

  if [[ "${REMOVED_IMAGES}" == "false" ]]; then
    info "Docker images are still on disk. To remove them later, run:"
    echo -e "    ${CYAN}docker image prune -a${NC}  — remove unused images"
    echo ""
  fi

  info "Docker and Docker Compose were ${BOLD}not${NC} removed."
  info "To reinstall BirdNET, run: ${CYAN}./scripts/install.sh${NC}"
  echo ""
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
main() {
  banner

  echo -e "${YELLOW}This will remove the BirdNET Modular System from this machine.${NC}"
  echo ""

  if ! confirm "Continue with uninstall?" "n"; then
    info "Uninstall cancelled."
    exit 0
  fi

  stop_services
  remove_volumes
  remove_images
  remove_config_files
  show_summary
}

main "$@"
