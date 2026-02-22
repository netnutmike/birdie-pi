# Design Document: Modular BirdNET System

## Overview

The Modular BirdNET System is a distributed, microservices-based bird detection platform that separates audio capture, processing, and visualization into independent, scalable services. The architecture enables deployment of multiple audio listeners across different locations while centralizing bird detection processing and data visualization.

### Key Design Principles

1. **Separation of Concerns**: Each microservice has a single, well-defined responsibility
2. **Scalability**: Services can be scaled independently based on load
3. **Resilience**: Services operate independently and handle failures gracefully
4. **Deployment Flexibility**: Support for single-host (Docker Compose) and distributed (Kubernetes) deployments
5. **Container-First**: All services packaged as multi-architecture Docker images
6. **Configuration-Driven**: YAML-based configuration with environment variable support

## Architecture

### System Architecture Diagram

```mermaid
graph TB
    subgraph "Edge Devices (Raspberry Pi)"
        L1[Listener Service 1]
        L2[Listener Service 2]
        L3[Listener Service N]
    end
    
    subgraph "Processing Layer"
        MQ[Message Queue<br/>Redis/RabbitMQ]
        D1[Decoder Service 1]
        D2[Decoder Service N]
    end
    
    subgraph "Application Layer"
        API[API Backend<br/>REST/GraphQL]
        DB[(Database<br/>PostgreSQL/SQLite)]
        FS[File Storage<br/>Audio Clips]
    end
    
    subgraph "Presentation Layer"
        WEB[Web Frontend<br/>React/Vue]
    end
    
    subgraph "External Services"
        BW[BirdWeather API]
        IMG[Bird Image API<br/>eBird/Macaulay]
        NOTIF[Notification Services<br/>Apprise]
    end
    
    L1 -->|Audio Segments| MQ
    L2 -->|Audio Segments| MQ
    L3 -->|Audio Segments| MQ
    
    MQ -->|Consume| D1
    MQ -->|Consume| D2
    
    D1 -->|Detections| API
    D2 -->|Detections| API
    D1 -->|Audio Clips| FS
    D2 -->|Audio Clips| FS
    
    API <-->|Query/Store| DB
    API <-->|Read/Write| FS
    API -->|Upload| BW
    API -->|Fetch Images| IMG
    API -->|Send| NOTIF
    
    WEB <-->|HTTP/WebSocket| API
    WEB -->|Stream| L1
    WEB -->|Stream| L2
    WEB -->|Stream| L3
```

### Deployment Architecture

The system supports three deployment models:

1. **All-in-One**: All services on a single device (development/small deployments)
2. **Distributed Edge**: Multiple listeners with centralized processing
3. **Kubernetes**: Full orchestration with auto-scaling and high availability

## Components and Interfaces

### 1. Listener Service

**Responsibility**: Capture audio from microphones and transmit to processing layer

**Technology Stack**:
- Language: Python 3.11+
- Audio Capture: PyAudio or ALSA
- Message Publishing: Redis client, Paho MQTT, or Pika (RabbitMQ)
- HTTP Server: FastAPI (for health checks and live streaming)

**Configuration** (listener-config.yaml):
```yaml
listener:
  id: "listener-01"
  location: "backyard-north"
  audio:
    device_index: 0
    sample_rate: 48000
    channels: 1
    chunk_duration_seconds: 3
    format: "int16"
  
message_queue:
  type: "redis"  # or "mqtt"
  host: "message-queue.local"
  port: 6379  # or 1883 for MQTT
  queue_name: "audio_segments"  # or topic for MQTT
  
storage:
  buffer_path: "/data/buffer"
  max_buffer_size_mb: 1000
  
api:
  backend_url: "http://api.local:8000"
  registration_interval_seconds: 60
  
streaming:
  enabled: true
  port: 8001
  format: "opus"
```

**Key Interfaces**:

```python
# Audio Capture Interface
class AudioCapture:
    def start_capture(self) -> None:
        """Start continuous audio capture"""
        
    def stop_capture(self) -> None:
        """Stop audio capture and cleanup"""
        
    def get_audio_segment(self) -> AudioSegment:
        """Get next audio segment from buffer"""

# Message Publisher Interface
class MessagePublisher:
    def publish_audio_segment(
        self, 
        segment: AudioSegment, 
        metadata: dict
    ) -> bool:
        """Publish audio segment to message queue"""
        
    def connect(self) -> bool:
        """Establish connection to message queue"""
        
    def disconnect(self) -> None:
        """Close connection to message queue"""

# API Registration Interface
class ListenerRegistration:
    def register(self, listener_info: dict) -> str:
        """Register listener with API backend"""
        
    def heartbeat(self, listener_id: str) -> bool:
        """Send heartbeat to indicate listener is alive"""
        
    def unregister(self, listener_id: str) -> None:
        """Unregister listener on shutdown"""
```

**Health Check Endpoint**:
- `GET /health` - Returns listener status, audio device info, queue connection status

**Live Stream Endpoint**:
- `GET /stream` - WebSocket or HTTP stream of live audio

### 2. Decoder Service

**Responsibility**: Process audio segments using BirdNET AI to identify bird species

**Technology Stack**:
- Language: Python 3.11+
- ML Framework: TensorFlow Lite
- BirdNET Model: Pre-trained TFLite model
- Message Consumption: Redis client, Paho MQTT, or Pika
- Audio Processing: librosa, scipy

**Configuration** (decoder-config.yaml):
```yaml
decoder:
  id: "decoder-01"
  model:
    path: "/models/BirdNET_GLOBAL_6K_V2.4_Model_FP32.tflite"
    labels_path: "/models/BirdNET_GLOBAL_6K_V2.4_Labels.txt"
  
  detection:
    confidence_threshold: 0.7
    overlap_seconds: 0.0
    sensitivity: 1.0
    species_list_path: "/config/species_list.txt"  # optional
  
message_queue:
  type: "redis"  # or "mqtt"
  host: "message-queue.local"
  port: 6379  # or 1883 for MQTT
  queue_name: "audio_segments"
  consumer_group: "decoders"
  prefetch_count: 1
  
api:
  backend_url: "http://api.local:8000"
  
storage:
  clips_path: "/data/clips"
  clip_padding_seconds: 2.0
  clip_format: "wav"
  
processing:
  max_workers: 2
  batch_size: 1
```

**Key Interfaces**:

```python
# BirdNET Model Interface
class BirdNETModel:
    def load_model(self, model_path: str, labels_path: str) -> None:
        """Load TFLite model and labels"""
        
    def predict(
        self, 
        audio_data: np.ndarray, 
        sample_rate: int
    ) -> List[Detection]:
        """Run inference on audio data"""
        
    def filter_by_species_list(
        self, 
        detections: List[Detection]
    ) -> List[Detection]:
        """Filter detections by configured species list"""

# Audio Clip Extractor Interface
class ClipExtractor:
    def extract_clip(
        self,
        audio_data: np.ndarray,
        detection: Detection,
        padding_seconds: float
    ) -> AudioClip:
        """Extract audio clip around detection with padding"""
        
    def save_clip(self, clip: AudioClip, path: str) -> str:
        """Save audio clip to file system"""

# Detection Publisher Interface
class DetectionPublisher:
    def publish_detection(
        self,
        detection: Detection,
        clip_path: str,
        listener_id: str
    ) -> bool:
        """Send detection to API backend"""
```

**Data Models**:

```python
@dataclass
class Detection:
    species_code: str
    common_name: str
    scientific_name: str
    confidence: float
    start_time: float
    end_time: float
    
@dataclass
class AudioSegment:
    listener_id: str
    timestamp: datetime
    sample_rate: int
    channels: int
    data: bytes
    format: str
```

### 3. Message Queue

**Responsibility**: Asynchronous communication between listeners and decoders

**Technology Options**:
1. **Redis Streams** (Recommended for simplicity)
   - Built-in persistence
   - Consumer groups for load balancing
   - Simple deployment
   - Good for moderate throughput
   
2. **Mosquitto MQTT** (Recommended for IoT/edge deployments)
   - Lightweight and efficient
   - Perfect for Raspberry Pi deployments
   - QoS levels for reliability
   - Widely used in IoT scenarios
   - Lower resource usage than RabbitMQ
   
3. **RabbitMQ** (For advanced routing)
   - More complex routing patterns
   - Better for very high throughput
   - More operational overhead

**Redis Streams Configuration**:
```yaml
redis:
  host: "localhost"
  port: 6379
  db: 0
  stream_name: "audio_segments"
  consumer_group: "decoders"
  max_len: 1000  # Trim stream to prevent unbounded growth
  retention_ms: 3600000  # 1 hour
```

**Mosquitto MQTT Configuration**:
```yaml
mqtt:
  broker_host: "localhost"
  broker_port: 1883
  username: "${MQTT_USERNAME}"
  password: "${MQTT_PASSWORD}"
  topics:
    audio_segments: "birdnet/audio/segments"
    detections: "birdnet/detections"
  qos: 1  # At least once delivery
  retain: false
  keepalive: 60
```

**Message Format**:
```json
{
  "listener_id": "listener-01",
  "timestamp": "2024-01-15T10:30:00Z",
  "audio_data": "<base64-encoded-audio>",
  "sample_rate": 48000,
  "channels": 1,
  "format": "int16",
  "duration_seconds": 3.0
}
```

### 4. API Backend

**Responsibility**: Business logic, data access, external integrations

**Technology Stack**:
- Language: Python 3.11+ with FastAPI or Node.js with Express
- API Style: RESTful with OpenAPI/Swagger
- Database ORM: SQLAlchemy (Python) or Prisma (Node.js)
- WebSocket: FastAPI WebSocket or Socket.io
- Authentication: JWT tokens
- Documentation: Swagger UI (auto-generated)

**Configuration** (api-config.yaml):
```yaml
api:
  host: "0.0.0.0"
  port: 8000
  cors_origins:
    - "http://localhost:3000"
    - "https://birdnet.example.com"
  
database:
  type: "postgresql"  # or "sqlite"
  host: "db.local"
  port: 5432
  database: "birdnet"
  username: "${DB_USER}"
  password: "${DB_PASSWORD}"
  
storage:
  clips_path: "/data/clips"
  spectrograms_path: "/data/spectrograms"
  max_clip_age_days: 30
  
authentication:
  jwt_secret: "${JWT_SECRET}"
  jwt_expiry_hours: 24
  enable_api_keys: true
  
integrations:
  birdweather:
    enabled: true
    api_key: "${BIRDWEATHER_API_KEY}"
    station_id: "${BIRDWEATHER_STATION_ID}"
  
  bird_images:
    provider: "ebird"  # or "macaulay"
    api_key: "${EBIRD_API_KEY}"
    cache_ttl_hours: 168  # 1 week
  
  notifications:
    apprise_urls:
      - "mailto://user:pass@gmail.com"
      - "discord://webhook_id/webhook_token"
    
notifications:
  rules:
    - species: ["AMRO", "NOCA"]  # American Robin, Northern Cardinal
      min_confidence: 0.8
      cooldown_minutes: 30
```

**API Endpoints**:

```
# Detections
GET    /api/v1/detections              # List detections with filtering
GET    /api/v1/detections/{id}         # Get detection details
GET    /api/v1/detections/{id}/audio   # Download audio clip
GET    /api/v1/detections/{id}/spectrogram  # Get spectrogram image
DELETE /api/v1/detections/{id}         # Delete detection

# Listeners
GET    /api/v1/listeners                # List registered listeners
GET    /api/v1/listeners/{id}           # Get listener details
POST   /api/v1/listeners                # Register new listener
PUT    /api/v1/listeners/{id}/heartbeat # Update listener heartbeat
DELETE /api/v1/listeners/{id}           # Unregister listener

# Species
GET    /api/v1/species                  # List all species
GET    /api/v1/species/{code}           # Get species details
GET    /api/v1/species/{code}/images    # Get species images

# Statistics
GET    /api/v1/stats/detections         # Detection statistics
GET    /api/v1/stats/species-diversity  # Species diversity metrics
GET    /api/v1/stats/hourly-activity    # Hourly detection patterns

# System
GET    /api/v1/system/health            # System health status
GET    /api/v1/system/config            # Get system configuration
PUT    /api/v1/system/config            # Update system configuration

# Real-time
WS     /api/v1/ws/detections            # WebSocket for real-time detections
WS     /api/v1/ws/system-status         # WebSocket for system status updates

# Documentation
GET    /docs                            # Swagger UI
GET    /openapi.json                    # OpenAPI specification
```

**Key Interfaces**:

```python
# Detection Service Interface
class DetectionService:
    def create_detection(self, detection_data: dict) -> Detection:
        """Store new detection in database"""
        
    def get_detections(
        self,
        start_date: datetime,
        end_date: datetime,
        species: Optional[List[str]] = None,
        listener_ids: Optional[List[str]] = None,
        min_confidence: Optional[float] = None
    ) -> List[Detection]:
        """Query detections with filters"""
        
    def delete_old_detections(self, days: int) -> int:
        """Delete detections older than specified days"""

# Listener Service Interface
class ListenerService:
    def register_listener(self, listener_data: dict) -> Listener:
        """Register new listener"""
        
    def update_heartbeat(self, listener_id: str) -> bool:
        """Update listener last_seen timestamp"""
        
    def get_active_listeners(self) -> List[Listener]:
        """Get listeners active in last 5 minutes"""

# BirdWeather Integration Interface
class BirdWeatherClient:
    def upload_detection(self, detection: Detection) -> bool:
        """Upload detection to BirdWeather"""
        
    def validate_credentials(self) -> bool:
        """Validate API key and station ID"""

# Bird Image Service Interface
class BirdImageService:
    def get_species_images(
        self, 
        species_code: str, 
        limit: int = 5
    ) -> List[BirdImage]:
        """Fetch images for species from external API"""
        
    def cache_image(self, image_url: str) -> str:
        """Download and cache image locally"""
```

### 5. Database Schema

**Technology**: PostgreSQL (production) or SQLite (development/small deployments)

**Schema**:

```sql
-- Listeners table
CREATE TABLE listeners (
    id VARCHAR(50) PRIMARY KEY,
    location VARCHAR(100) NOT NULL,
    latitude DECIMAL(9,6),
    longitude DECIMAL(9,6),
    registered_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    config JSONB
);

-- Detections table
CREATE TABLE detections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    listener_id VARCHAR(50) NOT NULL REFERENCES listeners(id),
    species_code VARCHAR(10) NOT NULL,
    common_name VARCHAR(100) NOT NULL,
    scientific_name VARCHAR(100) NOT NULL,
    confidence DECIMAL(4,3) NOT NULL,
    detected_at TIMESTAMP NOT NULL,
    start_time DECIMAL(10,3) NOT NULL,
    end_time DECIMAL(10,3) NOT NULL,
    audio_clip_path VARCHAR(500),
    spectrogram_path VARCHAR(500),
    uploaded_to_birdweather BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    
    INDEX idx_detected_at (detected_at),
    INDEX idx_species_code (species_code),
    INDEX idx_listener_id (listener_id),
    INDEX idx_confidence (confidence)
);

-- Species table (cached from BirdNET labels)
CREATE TABLE species (
    code VARCHAR(10) PRIMARY KEY,
    common_name VARCHAR(100) NOT NULL,
    scientific_name VARCHAR(100) NOT NULL,
    taxonomy_order INTEGER,
    
    INDEX idx_common_name (common_name)
);

-- Bird images cache
CREATE TABLE bird_images (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    species_code VARCHAR(10) NOT NULL REFERENCES species(code),
    image_url VARCHAR(500) NOT NULL,
    cached_path VARCHAR(500),
    photographer VARCHAR(100),
    license VARCHAR(50),
    source VARCHAR(50) NOT NULL,
    cached_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    
    INDEX idx_species_code (species_code)
);

-- Users table (for authentication)
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username VARCHAR(50) UNIQUE NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(20) NOT NULL DEFAULT 'user',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_login TIMESTAMP
);

-- API keys table
CREATE TABLE api_keys (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id),
    key_hash VARCHAR(255) NOT NULL,
    name VARCHAR(100) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP,
    last_used TIMESTAMP
);

-- System configuration
CREATE TABLE system_config (
    key VARCHAR(100) PRIMARY KEY,
    value JSONB NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

### 6. Web Frontend

**Responsibility**: User interface for visualization and system management

**Technology Stack**:
- Framework: React 18+ with TypeScript
- State Management: Zustand or Redux Toolkit
- UI Library: Material-UI (MUI) or Shadcn/ui
- Charts: Recharts or Chart.js
- Audio Player: Howler.js or WaveSurfer.js
- WebSocket: native WebSocket API or Socket.io-client
- Build Tool: Vite
- Styling: Tailwind CSS

**Configuration** (frontend-config.yaml):
```yaml
frontend:
  api_base_url: "${API_BASE_URL}"
  ws_base_url: "${WS_BASE_URL}"
  
features:
  enable_live_streams: true
  enable_notifications: true
  default_theme: "light"
  
map:
  provider: "openstreetmap"
  default_center: [40.7128, -74.0060]
  default_zoom: 10
```

**Key Pages/Components**:

1. **Dashboard**
   - Recent detections feed (real-time updates via WebSocket)
   - Active listeners status
   - Today's statistics (total detections, unique species)
   - Quick filters (by listener, species, time)

2. **Detections List**
   - Filterable/searchable table of all detections
   - Columns: timestamp, species (with image), listener, confidence, audio player
   - Pagination or infinite scroll
   - Export to CSV

3. **Detection Detail**
   - Species information and images
   - Audio player with waveform visualization
   - Spectrogram display
   - Detection metadata (timestamp, confidence, listener location)
   - Share/download options

4. **Live Streams**
   - Grid of live audio streams from all active listeners
   - Real-time spectrogram for each stream
   - Volume controls

5. **Analytics**
   - Species diversity charts (pie chart, bar chart)
   - Detection timeline (line chart by hour/day/month)
   - Heatmap of detection times
   - Listener comparison charts

6. **System Status**
   - Service health indicators
   - Listener status and locations (map view)
   - Queue depth and processing rate
   - Disk space usage

7. **Settings**
   - User preferences (theme, language, notifications)
   - System configuration (admin only)
   - Notification rules management
   - Species list configuration

**Component Interfaces**:

```typescript
// Detection Feed Component
interface DetectionFeedProps {
  listenerId?: string;
  speciesFilter?: string[];
  limit?: number;
  realtime?: boolean;
}

// Audio Player Component
interface AudioPlayerProps {
  audioUrl: string;
  spectrogram?: string;
  detection?: {
    startTime: number;
    endTime: number;
  };
}

// Listener Map Component
interface ListenerMapProps {
  listeners: Listener[];
  onListenerClick?: (listener: Listener) => void;
  showStatus?: boolean;
}

// Statistics Chart Component
interface StatsChartProps {
  type: 'species-diversity' | 'hourly-activity' | 'timeline';
  startDate: Date;
  endDate: Date;
  listenerId?: string;
}
```

**State Management**:

```typescript
// Global State Structure
interface AppState {
  auth: {
    user: User | null;
    token: string | null;
  };
  
  detections: {
    items: Detection[];
    filters: DetectionFilters;
    loading: boolean;
  };
  
  listeners: {
    items: Listener[];
    activeCount: number;
  };
  
  realtime: {
    connected: boolean;
    latestDetection: Detection | null;
  };
  
  ui: {
    theme: 'light' | 'dark';
    language: string;
    sidebarOpen: boolean;
  };
}
```

## Data Models

### Core Domain Models

```python
# Listener Model
class Listener:
    id: str
    location: str
    latitude: Optional[float]
    longitude: Optional[float]
    registered_at: datetime
    last_seen: datetime
    status: str  # 'active', 'inactive', 'error'
    config: dict

# Detection Model
class Detection:
    id: str
    listener_id: str
    species_code: str
    common_name: str
    scientific_name: str
    confidence: float
    detected_at: datetime
    start_time: float
    end_time: float
    audio_clip_path: Optional[str]
    spectrogram_path: Optional[str]
    uploaded_to_birdweather: bool

# Species Model
class Species:
    code: str
    common_name: str
    scientific_name: str
    taxonomy_order: int

# Bird Image Model
class BirdImage:
    id: str
    species_code: str
    image_url: str
    cached_path: Optional[str]
    photographer: Optional[str]
    license: Optional[str]
    source: str

# User Model
class User:
    id: str
    username: str
    email: str
    password_hash: str
    role: str  # 'admin', 'user', 'readonly'
    created_at: datetime
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system—essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*


### Property Reflection

After analyzing all acceptance criteria, I identified the following redundancies:
- Requirements 1.4 and 18.2 both cover audio segment publishing (consolidated into Property 1)
- Requirements 2.1 and 18.3 both cover message consumption (consolidated into Property 2)
- Requirements 2.3 and 21.1 both cover clip extraction (consolidated into Property 3)
- Requirements 3.2 and 21.4 both cover clip download endpoints (consolidated into one example test)

### Listener Service Properties

**Property 1: Listener registration on startup**
*For any* Listener_Service instance, when it starts, it should successfully register with the API_Backend and receive a confirmation.
**Validates: Requirements 1.2**

**Property 2: Audio segmentation consistency**
*For any* configured segment duration, captured audio should be split into segments matching that duration (within tolerance).
**Validates: Requirements 1.3**

**Property 3: Message publishing completeness**
*For any* completed audio segment, it should be published to the message queue with all required metadata (listener_id, timestamp, audio_data, sample_rate, channels).
**Validates: Requirements 1.4, 1.5, 18.2**

**Property 4: Network failure buffering**
*For any* audio segment captured during network outage, it should be buffered locally and published when connectivity is restored, maintaining chronological order.
**Validates: Requirements 1.6**

**Property 5: Audio configuration application**
*For any* valid audio configuration (sample_rate, bit_depth, channels), captured audio should match the specified parameters.
**Validates: Requirements 1.7**


### Decoder Service Properties

**Property 6: Message consumption and processing**
*For any* audio segment message in the queue, the Decoder_Service should consume and process it using the BirdNET model.
**Validates: Requirements 2.1, 2.2, 18.3**

**Property 7: Detection clip extraction**
*For any* detection with confidence above the threshold, an audio clip should be extracted with the configured padding.
**Validates: Requirements 2.3, 21.1, 21.2**

**Property 8: Detection data completeness**
*For any* stored detection, it should include all required fields: species_code, common_name, scientific_name, confidence, timestamp, listener_id, start_time, end_time.
**Validates: Requirements 2.4**

**Property 9: Message acknowledgment**
*For any* successfully processed audio segment, the message should be acknowledged to prevent reprocessing.
**Validates: Requirements 2.6**

**Property 10: Confidence threshold filtering**
*For any* configured confidence threshold, only detections with confidence >= threshold should be stored and reported.
**Validates: Requirements 2.7**

**Property 11: Species list filtering**
*For any* configured species list, only detections of species in the list should be reported.
**Validates: Requirements 20.1**

**Property 12: Audio clip format conversion**
*For any* configured audio format (WAV, MP3, FLAC), extracted clips should be saved in that format and be valid audio files.
**Validates: Requirements 21.3**

**Property 13: Unique clip identifiers**
*For any* set of extracted audio clips, all clip identifiers should be unique.
**Validates: Requirements 21.6**


### API Backend Properties

**Property 14: Detection query filtering**
*For any* combination of filters (time_range, species, listener_id, min_confidence), the API should return only detections matching all specified filters.
**Validates: Requirements 3.1**

**Property 15: Authentication enforcement**
*For any* protected endpoint, requests without valid authentication should be rejected with 401 status code.
**Validates: Requirements 3.5**

**Property 16: Real-time detection broadcasting**
*For any* new detection stored in the database, all connected WebSocket clients should receive the detection within 1 second.
**Validates: Requirements 3.6**

**Property 17: Error response format**
*For any* invalid API request, the response should include a descriptive error message and appropriate HTTP status code (4xx for client errors, 5xx for server errors).
**Validates: Requirements 3.8**

**Property 18: OpenAPI specification validity**
*For any* generated OpenAPI specification, it should be valid according to OpenAPI 3.0 schema and include all endpoints.
**Validates: Requirements 25.2**

**Property 19: Role-based access control**
*For any* user role (admin, user, readonly) and endpoint, access should be granted or denied according to the role's permissions.
**Validates: Requirements 22.2**

**Property 20: Authentication failure logging**
*For any* failed authentication attempt, the system should log the attempt with timestamp, username, and IP address.
**Validates: Requirements 22.5**

**Property 21: Session expiration**
*For any* user session, it should expire after the configured timeout period of inactivity.
**Validates: Requirements 22.6**


### Database and Storage Properties

**Property 22: Detection data integrity**
*For any* detection stored in the database, all required fields should be non-null and within valid ranges (confidence 0-1, timestamps valid).
**Validates: Requirements 5.1**

**Property 23: Referential integrity**
*For any* detection record, the referenced listener_id should exist in the listeners table, and if audio_clip_path is set, the file should exist.
**Validates: Requirements 5.6**

**Property 24: Automatic data cleanup**
*For any* disk space check, when available space falls below the threshold, the oldest audio clips should be deleted until space is above threshold.
**Validates: Requirements 5.5, 10.2**

**Property 25: Metadata preservation after clip deletion**
*For any* audio clip deletion, the associated detection metadata should remain in the database with audio_clip_path set to null.
**Validates: Requirements 10.3**

**Property 26: Retention policy enforcement**
*For any* configured retention policy (days or confidence threshold), clips not meeting the retention criteria should be deleted during cleanup.
**Validates: Requirements 10.5**

**Property 27: Cleanup action logging**
*For any* disk space cleanup operation, the action should be logged with timestamp, number of clips deleted, and space freed.
**Validates: Requirements 10.4**


### Configuration Properties

**Property 28: YAML configuration parsing**
*For any* valid YAML configuration file, the system should parse it without errors and apply all settings.
**Validates: Requirements 7.1**

**Property 29: Environment variable substitution**
*For any* configuration value with environment variable syntax (${VAR_NAME}), it should be replaced with the environment variable's value.
**Validates: Requirements 7.2**

**Property 30: Invalid configuration error messages**
*For any* invalid configuration file (malformed YAML, missing required fields, invalid values), the system should provide a clear error message indicating the specific problem.
**Validates: Requirements 7.6**


### Integration Properties

**Property 31: BirdWeather upload when enabled**
*For any* detection when BirdWeather integration is enabled, the detection should be uploaded to BirdWeather API with all required metadata.
**Validates: Requirements 8.1, 8.3**

**Property 32: BirdWeather retry with exponential backoff**
*For any* failed BirdWeather upload, the system should retry with exponentially increasing delays (e.g., 1s, 2s, 4s, 8s) up to a maximum number of attempts.
**Validates: Requirements 8.4**

**Property 33: BirdWeather rate limiting**
*For any* sequence of BirdWeather API calls, the rate should not exceed the configured limit (e.g., 10 requests per minute).
**Validates: Requirements 8.5**

**Property 34: Bird image caching**
*For any* bird species image fetched from external API, it should be cached locally, and subsequent requests for the same species should use the cached image.
**Validates: Requirements 26.3**


### Notification Properties

**Property 35: Notification rule evaluation**
*For any* detection and configured notification rules, notifications should be sent if and only if the detection matches at least one rule (species and confidence threshold).
**Validates: Requirements 9.1, 9.3**

**Property 36: Notification cooldown enforcement**
*For any* species with a configured cooldown period, notifications for that species should not be sent more frequently than the cooldown period allows.
**Validates: Requirements 9.5**

**Property 37: Per-listener notification settings**
*For any* detection from a listener with notifications disabled, no notifications should be sent regardless of rule matches.
**Validates: Requirements 9.6**


### Message Queue Properties

**Property 38: Message persistence during decoder unavailability**
*For any* audio segment message published when no decoders are available, the message should remain in the queue until a decoder consumes it.
**Validates: Requirements 18.4**

**Property 39: Failed message retry and dead letter queue**
*For any* message that fails processing, it should be retried according to the retry policy, and after max retries, moved to the dead letter queue.
**Validates: Requirements 18.7**

## Error Handling

### Error Categories and Strategies

1. **Network Errors**
   - Listener to Message Queue: Buffer locally, retry with exponential backoff
   - Decoder to API: Retry with exponential backoff, log failures
   - API to External Services: Retry with backoff, cache when possible, graceful degradation

2. **Processing Errors**
   - Invalid Audio Data: Log error, skip segment, continue processing
   - BirdNET Model Errors: Log error, retry once, move to dead letter queue if persistent
   - Database Errors: Retry transient errors, alert on persistent failures

3. **Configuration Errors**
   - Invalid YAML: Fail fast with clear error message indicating line/field
   - Missing Required Fields: Fail fast with list of missing fields
   - Invalid Values: Fail fast with expected vs actual values

4. **Authentication/Authorization Errors**
   - Invalid Credentials: Return 401 with generic message (avoid leaking info)
   - Insufficient Permissions: Return 403 with required role
   - Expired Session: Return 401 and clear session

5. **Resource Errors**
   - Disk Full: Trigger emergency cleanup, alert administrators
   - Memory Pressure: Reduce batch sizes, trigger garbage collection
   - Queue Full: Apply backpressure to listeners, alert administrators

### Error Response Format

All API errors follow this structure:

```json
{
  "error": {
    "code": "DETECTION_NOT_FOUND",
    "message": "Detection with ID abc-123 not found",
    "details": {
      "detection_id": "abc-123"
    },
    "timestamp": "2024-01-15T10:30:00Z",
    "request_id": "req-xyz-789"
  }
}
```

### Logging Strategy

- **Structured Logging**: JSON format with consistent fields (timestamp, level, service, message, context)
- **Log Levels**: DEBUG (development), INFO (normal operations), WARN (recoverable issues), ERROR (failures), CRITICAL (system-wide issues)
- **Correlation IDs**: Track requests across services using correlation IDs
- **PII Handling**: Never log sensitive data (passwords, API keys, audio content)


## Testing Strategy

### Dual Testing Approach

The system requires both unit testing and property-based testing for comprehensive coverage:

- **Unit Tests**: Verify specific examples, edge cases, and integration points
- **Property Tests**: Verify universal properties across randomized inputs

Both approaches are complementary and necessary. Unit tests catch concrete bugs in specific scenarios, while property tests verify general correctness across a wide input space.

### Property-Based Testing

**Framework Selection**:
- Python services: **Hypothesis** (mature, excellent shrinking, integrates with pytest)
- TypeScript/JavaScript: **fast-check** (comprehensive, good TypeScript support)

**Configuration**:
- Minimum 100 iterations per property test (due to randomization)
- Each test tagged with: `Feature: modular-birdnet, Property {N}: {property_text}`
- Seed-based reproducibility for failed tests
- Automatic shrinking to find minimal failing examples

**Property Test Examples**:

```python
# Example: Property 3 - Message publishing completeness
from hypothesis import given, strategies as st
import pytest

@given(
    listener_id=st.text(min_size=1, max_size=50),
    audio_data=st.binary(min_size=1000, max_size=100000),
    sample_rate=st.integers(min_value=8000, max_value=48000),
    channels=st.integers(min_value=1, max_value=2)
)
@pytest.mark.property_test
def test_message_publishing_completeness(listener_id, audio_data, sample_rate, channels):
    """
    Feature: modular-birdnet, Property 3: Message publishing completeness
    For any completed audio segment, it should be published with all required metadata
    """
    segment = AudioSegment(
        listener_id=listener_id,
        data=audio_data,
        sample_rate=sample_rate,
        channels=channels,
        timestamp=datetime.now()
    )
    
    publisher = MessagePublisher()
    message = publisher.create_message(segment)
    
    # Verify all required fields are present
    assert message["listener_id"] == listener_id
    assert message["audio_data"] is not None
    assert message["sample_rate"] == sample_rate
    assert message["channels"] == channels
    assert "timestamp" in message
```

```python
# Example: Property 10 - Confidence threshold filtering
@given(
    detections=st.lists(
        st.builds(
            Detection,
            confidence=st.floats(min_value=0.0, max_value=1.0),
            species_code=st.text(min_size=4, max_size=6)
        ),
        min_size=0,
        max_size=100
    ),
    threshold=st.floats(min_value=0.0, max_value=1.0)
)
@pytest.mark.property_test
def test_confidence_threshold_filtering(detections, threshold):
    """
    Feature: modular-birdnet, Property 10: Confidence threshold filtering
    For any configured threshold, only detections >= threshold should be stored
    """
    decoder = DecoderService(confidence_threshold=threshold)
    filtered = decoder.filter_detections(detections)
    
    # All filtered detections should meet threshold
    assert all(d.confidence >= threshold for d in filtered)
    
    # No detections above threshold should be excluded
    expected_count = sum(1 for d in detections if d.confidence >= threshold)
    assert len(filtered) == expected_count
```

### Unit Testing

**Framework Selection**:
- Python: pytest with pytest-asyncio for async tests
- TypeScript: Jest or Vitest

**Unit Test Focus Areas**:

1. **Edge Cases**
   - Empty audio segments
   - Zero-length detections
   - Boundary confidence values (0.0, 1.0)
   - Maximum field lengths

2. **Integration Points**
   - API endpoint contracts
   - Database schema compliance
   - Message queue message formats
   - External API integrations (mocked)

3. **Error Conditions**
   - Network timeouts
   - Invalid authentication
   - Malformed requests
   - Database constraint violations

4. **Specific Examples**
   - Known bird species detection
   - Specific configuration scenarios
   - Authentication flows
   - File format conversions

**Unit Test Examples**:

```python
# Example: API endpoint for retrieving audio clips
def test_get_audio_clip_endpoint(client, sample_detection):
    """Test that audio clip endpoint returns correct file"""
    response = client.get(f"/api/v1/detections/{sample_detection.id}/audio")
    
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "audio/wav"
    assert len(response.content) > 0

# Example: Listener registration
def test_listener_registration(api_client):
    """Test that listener can register with API"""
    listener_data = {
        "id": "test-listener-01",
        "location": "backyard",
        "latitude": 40.7128,
        "longitude": -74.0060
    }
    
    response = api_client.post("/api/v1/listeners", json=listener_data)
    
    assert response.status_code == 201
    assert response.json()["id"] == "test-listener-01"
    assert response.json()["status"] == "active"

# Example: Invalid configuration error message
def test_invalid_config_error_message():
    """Test that invalid config provides clear error"""
    invalid_yaml = """
    listener:
      sample_rate: "not_a_number"
    """
    
    with pytest.raises(ConfigError) as exc_info:
        load_config(invalid_yaml)
    
    assert "sample_rate" in str(exc_info.value)
    assert "must be an integer" in str(exc_info.value)
```

### Integration Testing

**Scope**: Test interactions between services using Docker Compose

**Test Scenarios**:
1. End-to-end detection flow: Listener → Queue → Decoder → API → Database
2. Real-time WebSocket updates
3. BirdWeather upload integration (with mock server)
4. Authentication and authorization flows
5. Disk space cleanup triggers

### Performance Testing

**Key Metrics**:
- Listener: Audio capture latency, message publishing rate
- Decoder: Processing time per segment, throughput (segments/second)
- API: Response time (p50, p95, p99), requests per second
- Database: Query performance for common filters

**Load Testing**:
- Simulate multiple listeners (10-50)
- Sustained detection rate (1-10 detections/minute)
- Concurrent API users (10-100)

### Test Coverage Goals

- Unit test coverage: >80% for business logic
- Property test coverage: All 39 correctness properties implemented
- Integration test coverage: All critical user flows
- API endpoint coverage: 100% of endpoints tested

### Continuous Testing

- Run unit tests on every commit (GitHub Actions)
- Run property tests on every PR
- Run integration tests nightly
- Run performance tests weekly
- Monitor test execution time and flakiness

