# Implementation Plan: Modular BirdNET System

## Overview

This implementation plan breaks down the Modular BirdNET System into discrete, incremental coding tasks. The system will be built using Python for all backend services, with a modern web frontend. Each task builds on previous work, with property-based tests integrated throughout to ensure correctness.

The implementation follows this order:
1. Project structure and shared utilities
2. Message queue infrastructure
3. Listener service (audio capture and publishing)
4. Decoder service (BirdNET processing)
5. Database schema and models
6. API backend (REST endpoints, WebSocket, integrations)
7. Web frontend (React with TypeScript)
8. Deployment configuration (Docker, Docker Compose, Kubernetes)

## Tasks

- [x] 1. Set up project structure and development environment
  - Create monorepo structure with separate directories for each service
  - Set up Python virtual environments and dependency management (Poetry or pip-tools)
  - Create shared Python package for common utilities and data models
  - Set up pytest with pytest-asyncio and Hypothesis for property-based testing
  - Create .gitignore, README.md, and basic documentation structure
  - Set up pre-commit hooks for code formatting (black, isort) and linting (ruff)
  - _Requirements: 15.1, 15.5, 17.1, 17.4_

- [ ] 2. Implement shared data models and utilities
  - [ ] 2.1 Create core data models (Pydantic)
    - Define AudioSegment, Detection, Listener, Species, BirdImage models
    - Add validation rules and field constraints
    - Implement serialization/deserialization methods
    - _Requirements: 1.5, 2.4, 5.1_
  
  - [ ] 2.2 Write property test for data model validation
    - **Property 22: Detection data integrity**
    - **Validates: Requirements 5.1**
  
  - [ ] 2.3 Create configuration management module
    - Implement YAML configuration parser with Pydantic
    - Add environment variable substitution support
    - Create configuration validation with clear error messages
    - _Requirements: 7.1, 7.2, 7.6_
  
  - [ ] 2.4 Write property tests for configuration
    - **Property 28: YAML configuration parsing**
    - **Property 29: Environment variable substitution**
    - **Property 30: Invalid configuration error messages**
    - **Validates: Requirements 7.1, 7.2, 7.6**
  
  - [ ] 2.5 Create logging utilities
    - Implement structured JSON logging with correlation IDs
    - Add log level configuration
    - Create context managers for request tracing
    - _Requirements: Error Handling section_

- [ ] 3. Implement message queue abstraction layer
  - [ ] 3.1 Create message queue interface and implementations
    - Define abstract MessagePublisher and MessageConsumer interfaces
    - Implement Redis Streams adapter
    - Implement Mosquitto MQTT adapter (using paho-mqtt)
    - Add connection management and retry logic
    - _Requirements: 18.1, 18.4_
  
  - [ ] 3.2 Write property test for message persistence
    - **Property 38: Message persistence during decoder unavailability**
    - **Validates: Requirements 18.4**
  
  - [ ] 3.3 Write property test for retry and dead letter queue
    - **Property 39: Failed message retry and dead letter queue**
    - **Validates: Requirements 18.7**
  
  - [ ] 3.4 Create message queue factory
    - Implement factory pattern to instantiate correct adapter based on config
    - Add configuration validation for each adapter type
    - _Requirements: 7.1_

- [ ] 4. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 5. Implement Listener Service
  - [ ] 5.1 Create audio capture module
    - Implement AudioCapture class using PyAudio
    - Add support for configurable sample rate, channels, and chunk duration
    - Implement continuous capture with buffering
    - Handle audio device errors gracefully
    - _Requirements: 1.3, 1.7_
  
  - [ ] 5.2 Write property tests for audio capture
    - **Property 2: Audio segmentation consistency**
    - **Property 5: Audio configuration application**
    - **Validates: Requirements 1.3, 1.7**
  
  - [ ] 5.3 Implement listener registration with API
    - Create ListenerRegistration class with HTTP client
    - Implement registration on startup
    - Add periodic heartbeat mechanism
    - Handle registration failures with retry
    - _Requirements: 1.2_
  
  - [ ] 5.4 Write property test for listener registration
    - **Property 1: Listener registration on startup**
    - **Validates: Requirements 1.2**
  
  - [ ] 5.5 Implement audio segment publishing
    - Create audio segment message formatter
    - Integrate with message queue publisher
    - Add metadata (listener_id, timestamp, audio parameters)
    - Implement local buffering for network failures
    - _Requirements: 1.4, 1.5, 1.6_
  
  - [ ] 5.6 Write property tests for message publishing
    - **Property 3: Message publishing completeness**
    - **Property 4: Network failure buffering**
    - **Validates: Requirements 1.4, 1.5, 1.6**
  
  - [ ] 5.7 Implement live audio streaming endpoint
    - Create FastAPI application with WebSocket endpoint
    - Stream audio in real-time using Opus codec
    - Add health check endpoint
    - _Requirements: 11.1, 11.2_
  
  - [ ] 5.8 Create listener service main application
    - Wire together all listener components
    - Add graceful shutdown handling
    - Implement configuration loading
    - Add command-line interface
    - _Requirements: 1.1_

- [ ] 6. Implement Decoder Service
  - [ ] 6.1 Create BirdNET model wrapper
    - Load TFLite model and labels
    - Implement prediction method with audio preprocessing
    - Add species list filtering support
    - Cache model in memory for performance
    - _Requirements: 2.2, 20.1_
  
  - [ ] 6.2 Write property test for species filtering
    - **Property 11: Species list filtering**
    - **Validates: Requirements 20.1**
  
  - [ ] 6.3 Implement audio clip extraction
    - Create ClipExtractor class
    - Extract clips with configurable padding
    - Support multiple output formats (WAV, MP3, FLAC)
    - Generate unique clip identifiers
    - _Requirements: 2.3, 21.2, 21.3, 21.6_
  
  - [ ] 6.4 Write property tests for clip extraction
    - **Property 7: Detection clip extraction**
    - **Property 12: Audio clip format conversion**
    - **Property 13: Unique clip identifiers**
    - **Validates: Requirements 2.3, 21.2, 21.3, 21.6**
  
  - [ ] 6.5 Implement message consumer and processor
    - Create audio segment consumer from message queue
    - Process segments through BirdNET model
    - Apply confidence threshold filtering
    - Acknowledge messages after successful processing
    - _Requirements: 2.1, 2.2, 2.6, 2.7_
  
  - [ ] 6.6 Write property tests for decoder processing
    - **Property 6: Message consumption and processing**
    - **Property 9: Message acknowledgment**
    - **Property 10: Confidence threshold filtering**
    - **Validates: Requirements 2.1, 2.2, 2.6, 2.7**
  
  - [ ] 6.7 Implement detection publisher to API
    - Create HTTP client for API backend
    - Send detections with all required metadata
    - Upload audio clips to file storage
    - Handle API errors with retry logic
    - _Requirements: 2.4_
  
  - [ ] 6.8 Write property test for detection data completeness
    - **Property 8: Detection data completeness**
    - **Validates: Requirements 2.4**
  
  - [ ] 6.9 Create decoder service main application
    - Wire together all decoder components
    - Support multiple worker threads for parallel processing
    - Add graceful shutdown handling
    - Implement configuration loading
    - _Requirements: 2.5_

- [ ] 7. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 8. Implement database schema and ORM models
  - [ ] 8.1 Create database schema with migrations
    - Set up Alembic for database migrations
    - Create tables: listeners, detections, species, bird_images, users, api_keys, system_config
    - Add indexes for common query patterns
    - Support both PostgreSQL and SQLite
    - _Requirements: 5.1, 5.2, 5.3, 5.7_
  
  - [ ] 8.2 Create SQLAlchemy ORM models
    - Define models matching database schema
    - Add relationships and foreign keys
    - Implement model validation
    - _Requirements: 5.1, 5.6_
  
  - [ ] 8.3 Write property test for referential integrity
    - **Property 23: Referential integrity**
    - **Validates: Requirements 5.6**

- [ ] 9. Implement API Backend - Core Services
  - [ ] 9.1 Create FastAPI application structure
    - Set up FastAPI app with CORS middleware
    - Configure database connection pooling
    - Add request logging middleware
    - Implement error handlers
    - _Requirements: 3.8_
  
  - [ ] 9.2 Write property test for error responses
    - **Property 17: Error response format**
    - **Validates: Requirements 3.8**
  
  - [ ] 9.3 Implement authentication and authorization
    - Create JWT token generation and validation
    - Implement password hashing (bcrypt)
    - Add API key authentication support
    - Create role-based access control decorators
    - Implement session management with expiration
    - _Requirements: 22.1, 22.2, 22.5, 22.6_
  
  - [ ] 9.4 Write property tests for authentication
    - **Property 15: Authentication enforcement**
    - **Property 19: Role-based access control**
    - **Property 20: Authentication failure logging**
    - **Property 21: Session expiration**
    - **Validates: Requirements 3.5, 22.2, 22.5, 22.6**

- [ ] 10. Implement API Backend - Detection Endpoints
  - [ ] 10.1 Create detection service layer
    - Implement DetectionService with CRUD operations
    - Add filtering by time range, species, listener, confidence
    - Implement pagination for large result sets
    - Add detection statistics aggregation
    - _Requirements: 3.1_
  
  - [ ] 10.2 Write property test for detection filtering
    - **Property 14: Detection query filtering**
    - **Validates: Requirements 3.1**
  
  - [ ] 10.3 Create detection REST endpoints
    - GET /api/v1/detections - List with filters
    - GET /api/v1/detections/{id} - Get details
    - GET /api/v1/detections/{id}/audio - Download clip
    - GET /api/v1/detections/{id}/spectrogram - Get spectrogram
    - DELETE /api/v1/detections/{id} - Delete detection
    - POST /api/v1/detections - Create detection (internal use)
    - _Requirements: 3.1, 3.2_
  
  - [ ] 10.4 Write unit tests for detection endpoints
    - Test successful retrieval, filtering, and deletion
    - Test error cases (not found, unauthorized)
    - _Requirements: 3.1, 3.2_

- [ ] 11. Implement API Backend - Listener Endpoints
  - [ ] 11.1 Create listener service layer
    - Implement ListenerService with registration and status management
    - Add heartbeat update mechanism
    - Track active vs inactive listeners
    - _Requirements: 3.3_
  
  - [ ] 11.2 Create listener REST endpoints
    - GET /api/v1/listeners - List all listeners
    - GET /api/v1/listeners/{id} - Get listener details
    - POST /api/v1/listeners - Register listener
    - PUT /api/v1/listeners/{id}/heartbeat - Update heartbeat
    - DELETE /api/v1/listeners/{id} - Unregister listener
    - _Requirements: 3.3_
  
  - [ ] 11.3 Write unit tests for listener endpoints
    - Test registration, heartbeat, and status tracking
    - _Requirements: 3.3_

- [ ] 12. Implement API Backend - Real-time and Additional Endpoints
  - [ ] 12.1 Create WebSocket endpoint for real-time detections
    - Implement WebSocket connection management
    - Broadcast new detections to all connected clients
    - Add connection authentication
    - Handle client disconnections gracefully
    - _Requirements: 3.6_
  
  - [ ] 12.2 Write property test for real-time broadcasting
    - **Property 16: Real-time detection broadcasting**
    - **Validates: Requirements 3.6**
  
  - [ ] 12.3 Create species and statistics endpoints
    - GET /api/v1/species - List all species
    - GET /api/v1/species/{code} - Get species details
    - GET /api/v1/species/{code}/images - Get species images
    - GET /api/v1/stats/detections - Detection statistics
    - GET /api/v1/stats/species-diversity - Diversity metrics
    - GET /api/v1/stats/hourly-activity - Hourly patterns
    - _Requirements: 3.4, 13.1, 13.2, 13.3_
  
  - [ ] 12.4 Create system endpoints
    - GET /api/v1/system/health - System health status
    - GET /api/v1/system/config - Get configuration
    - PUT /api/v1/system/config - Update configuration (admin only)
    - _Requirements: 3.4, 19.1_

- [ ] 13. Implement API Backend - Swagger Documentation
  - [ ] 13.1 Add OpenAPI annotations to all endpoints
    - Add docstrings with parameter descriptions
    - Define request/response schemas
    - Add example values
    - Document authentication requirements
    - Document error responses
    - _Requirements: 25.1, 25.3, 25.4, 25.5, 25.6, 25.7_
  
  - [ ] 13.2 Write property test for OpenAPI spec validity
    - **Property 18: OpenAPI specification validity**
    - **Validates: Requirements 25.2**
  
  - [ ] 13.3 Configure Swagger UI
    - Enable Swagger UI at /docs
    - Serve OpenAPI JSON at /openapi.json
    - Add API authentication to Swagger UI
    - _Requirements: 25.1, 25.9_

- [ ] 14. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 15. Implement API Backend - External Integrations
  - [ ] 15.1 Create BirdWeather integration
    - Implement BirdWeatherClient with API calls
    - Add detection upload with required metadata
    - Implement retry with exponential backoff
    - Add rate limiting to respect API limits
    - _Requirements: 8.1, 8.3, 8.4, 8.5_
  
  - [ ] 15.2 Write property tests for BirdWeather integration
    - **Property 31: BirdWeather upload when enabled**
    - **Property 32: BirdWeather retry with exponential backoff**
    - **Property 33: BirdWeather rate limiting**
    - **Validates: Requirements 8.1, 8.3, 8.4, 8.5**
  
  - [ ] 15.3 Create bird image service
    - Implement BirdImageService with eBird/Macaulay API integration
    - Add image caching to local storage
    - Store image metadata in database
    - Handle API errors gracefully
    - _Requirements: 26.2, 26.3, 26.8_
  
  - [ ] 15.4 Write property test for image caching
    - **Property 34: Bird image caching**
    - **Validates: Requirements 26.3**
  
  - [ ] 15.5 Create notification service
    - Integrate Apprise library for multi-platform notifications
    - Implement notification rule evaluation
    - Add cooldown period enforcement
    - Support per-listener notification settings
    - _Requirements: 9.1, 9.2, 9.3, 9.5, 9.6_
  
  - [ ] 15.6 Write property tests for notifications
    - **Property 35: Notification rule evaluation**
    - **Property 36: Notification cooldown enforcement**
    - **Property 37: Per-listener notification settings**
    - **Validates: Requirements 9.1, 9.3, 9.5, 9.6**

- [ ] 16. Implement disk space management
  - [ ] 16.1 Create disk space monitor
    - Implement periodic disk space checking
    - Calculate space used by audio clips
    - Track space thresholds from configuration
    - _Requirements: 10.1_
  
  - [ ] 16.2 Implement cleanup service
    - Delete oldest clips when threshold exceeded
    - Apply retention policies (age, confidence)
    - Preserve detection metadata after clip deletion
    - Log all cleanup actions
    - _Requirements: 5.5, 10.2, 10.3, 10.4, 10.5_
  
  - [ ] 16.3 Write property tests for disk management
    - **Property 24: Automatic data cleanup**
    - **Property 25: Metadata preservation after clip deletion**
    - **Property 26: Retention policy enforcement**
    - **Property 27: Cleanup action logging**
    - **Validates: Requirements 5.5, 10.2, 10.3, 10.4, 10.5**

- [ ] 17. Implement Web Frontend - Project Setup
  - [ ] 17.1 Create React application with TypeScript
    - Initialize Vite project with React and TypeScript
    - Set up Tailwind CSS for styling
    - Configure routing with React Router
    - Set up state management with Zustand
    - Add API client with axios
    - _Requirements: 4.1_
  
  - [ ] 17.2 Create authentication context and components
    - Implement login/logout functionality
    - Add JWT token storage and refresh
    - Create protected route wrapper
    - Build login page UI
    - _Requirements: 22.3_

- [ ] 18. Implement Web Frontend - Core Components
  - [ ] 18.1 Create dashboard page
    - Display recent detections feed with real-time updates
    - Show active listener status cards
    - Display today's statistics (total detections, unique species)
    - Add quick filters (listener, species, time)
    - _Requirements: 4.1, 4.5_
  
  - [ ] 18.2 Create detections list page
    - Build filterable/searchable detection table
    - Add pagination or infinite scroll
    - Display species with thumbnail images
    - Integrate audio player for each detection
    - Add export to CSV functionality
    - _Requirements: 4.2, 4.4, 13.4_
  
  - [ ] 18.3 Create detection detail page
    - Display species information and images
    - Show audio player with waveform visualization
    - Display spectrogram
    - Show detection metadata
    - Add share/download options
    - _Requirements: 4.2, 4.3, 4.4, 12.1_
  
  - [ ] 18.4 Create live streams page
    - Display grid of live audio streams from listeners
    - Show real-time spectrogram for each stream
    - Add volume controls
    - Indicate offline listeners
    - _Requirements: 4.7, 11.1, 11.2_

- [ ] 19. Implement Web Frontend - Analytics and System Pages
  - [ ] 19.1 Create analytics page
    - Build species diversity charts (pie, bar)
    - Display detection timeline (line chart)
    - Show heatmap of detection times
    - Add listener comparison charts
    - Make charts interactive with filtering
    - _Requirements: 4.6, 13.1, 13.2, 13.3, 13.5_
  
  - [ ] 19.2 Create system status page
    - Display service health indicators
    - Show listener locations on map
    - Display queue depth and processing rate
    - Show disk space usage
    - _Requirements: 4.8, 19.2, 19.3, 19.5_
  
  - [ ] 19.3 Create settings page
    - User preferences (theme, language, notifications)
    - System configuration (admin only)
    - Notification rules management
    - Species list configuration
    - _Requirements: 4.10, 9.1, 9.6, 20.3_

- [ ] 20. Implement Web Frontend - Real-time Features
  - [ ] 20.1 Add WebSocket integration
    - Connect to WebSocket endpoint on app load
    - Handle real-time detection updates
    - Update UI components when new detections arrive
    - Show connection status indicator
    - Reconnect on connection loss
    - _Requirements: 3.6, 4.5_
  
  - [ ] 20.2 Implement notification system
    - Show toast notifications for new detections
    - Add browser notification support
    - Make notifications dismissible
    - _Requirements: 4.5_
  
  - [ ] 20.3 Add theme and internationalization support
    - Implement light/dark theme toggle
    - Set up i18n with react-i18next
    - Add language selector
    - Create English translation files
    - _Requirements: 4.10, 14.1, 14.2, 14.3_

- [ ] 21. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 22. Create Docker containers for all services
  - [ ] 22.1 Create Dockerfile for Listener Service
    - Use multi-stage build for smaller image
    - Support arm64 and amd64 architectures
    - Install audio dependencies (ALSA, PyAudio)
    - Copy application code and dependencies
    - Set up entrypoint script
    - _Requirements: 6.1, 6.2, 6.6_
  
  - [ ] 22.2 Create Dockerfile for Decoder Service
    - Use multi-stage build
    - Support multi-architecture
    - Include TensorFlow Lite and audio processing libraries
    - Download BirdNET model during build
    - _Requirements: 6.1, 6.2, 6.6_
  
  - [ ] 22.3 Create Dockerfile for API Backend
    - Use multi-stage build
    - Support multi-architecture
    - Include all Python dependencies
    - Set up database migration on startup
    - _Requirements: 6.1, 6.2, 6.6_
  
  - [ ] 22.4 Create Dockerfile for Web Frontend
    - Use multi-stage build (build + nginx)
    - Build React app for production
    - Serve with nginx
    - Support runtime environment variable injection
    - _Requirements: 6.1, 6.2, 6.6_

- [ ] 23. Create deployment configurations
  - [ ] 23.1 Create Docker Compose configuration
    - Define all services (listener, decoder, api, frontend, db, redis/mqtt)
    - Set up service dependencies and health checks
    - Configure volumes for persistent data
    - Add environment variable configuration
    - Create separate dev and prod compose files
    - _Requirements: 6.3, 17.1_
  
  - [ ] 23.2 Create Kubernetes manifests
    - Create Deployments for each service
    - Create Services for inter-service communication
    - Create ConfigMaps for configuration
    - Create Secrets for sensitive values
    - Define resource requests and limits
    - Create PersistentVolumeClaims for storage
    - _Requirements: 6.4, 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.7_
  
  - [ ] 23.3 Create example configuration files
    - Create example YAML configs for each service
    - Document all configuration parameters
    - Provide sensible defaults
    - Add comments explaining each option
    - _Requirements: 7.7, 15.7_

- [ ] 24. Create deployment automation scripts
  - [ ] 24.1 Create installation script for Raspberry Pi
    - Check for required dependencies
    - Install Docker and Docker Compose if missing
    - Prompt for configuration values
    - Generate configuration files
    - Pull Docker images
    - Start services
    - _Requirements: 23.1, 23.2, 23.3, 23.4, 23.5, 23.6_
  
  - [ ] 24.2 Create uninstall script
    - Stop all services
    - Remove Docker containers and images
    - Optionally remove data volumes
    - Clean up configuration files
    - _Requirements: 23.7_

- [ ] 25. Set up CI/CD pipelines
  - [ ] 25.1 Create GitHub Actions workflow for testing
    - Run unit tests on every push
    - Run property tests on every PR
    - Check code formatting and linting
    - Generate test coverage reports
    - _Requirements: 16.1, 16.3_
  
  - [ ] 25.2 Create GitHub Actions workflow for Docker builds
    - Build multi-architecture images
    - Tag with semantic version and 'latest'
    - Push to Docker Hub
    - Trigger on main branch merge and tags
    - _Requirements: 16.2, 16.4, 16.6, 16.7_
  
  - [ ] 25.3 Configure Renovate bot
    - Set up Renovate configuration
    - Configure auto-merge for minor updates
    - Group related dependencies
    - _Requirements: 16.5_

- [ ] 26. Create comprehensive documentation
  - [ ] 26.1 Write README.md
    - Project overview and features
    - Architecture diagram
    - Quick start guide
    - Link to detailed documentation
    - _Requirements: 15.1_
  
  - [ ] 26.2 Create user documentation
    - Installation guide (Docker, Docker Compose, K8s)
    - Configuration guide
    - Usage guide with screenshots
    - Troubleshooting section
    - _Requirements: 15.6, 15.8_
  
  - [ ] 26.3 Create developer documentation
    - Architecture deep dive
    - API documentation
    - Contributing guide
    - Development environment setup
    - Testing guide
    - _Requirements: 15.2, 15.6, 17.6_
  
  - [ ] 26.4 Create additional repository files
    - CONTRIBUTING.md with contribution guidelines
    - LICENSE file (choose appropriate open-source license)
    - CODE_OF_CONDUCT.md
    - _Requirements: 15.2, 15.3, 15.4_

- [ ] 27. Final checkpoint - End-to-end testing
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- All tasks are required for a complete implementation
- Each task references specific requirements for traceability
- Property tests validate universal correctness properties across randomized inputs
- Unit tests validate specific examples, edge cases, and integration points
- The implementation uses Python for all backend services and React with TypeScript for the frontend
- Message queue supports both Redis Streams and Mosquitto MQTT
- All services are containerized with multi-architecture support (arm64 for Raspberry Pi, amd64 for servers)
