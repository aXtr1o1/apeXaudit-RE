# Data Requirement Document (DRD)
## Gsquare Speech Emotion Recognition (SER) System with SageMaker

**Project Name:** Gsquare Deal Review System - Speech Emotion Recognition  
**Version:** v1.0  
**Date:** January 2025  
**Document Type:** Data Requirements for AI/ML Model Training and Production Deployment

---

## 1. Introduction

### 1.1 Purpose
This document defines the complete data requirements for the Gsquare Speech Emotion Recognition (SER) system deployed via AWS SageMaker. The system analyzes sales/support call audio to detect emotional states and provides comprehensive deal review insights. This DRD covers both the data needed for model training/validation and the operational data requirements for production deployment.

### 1.2 Scope
- **AI/ML Data**: Training, validation, and test datasets for SER model development
- **Production Data**: Real-time audio processing and inference data
- **Integration Data**: API payloads, audio formats, and system configurations
- **Monitoring Data**: Performance metrics, model drift detection, and quality assurance

### 1.3 System Overview
The Gsquare SER system combines:
- **SageMaker Endpoint**: Hosts the HuggingFace-based SER model (`firdhokk/speech-emotion-recognition-with-openai-whisper-large-v3`)
- **Audio Processing Pipeline**: Converts various audio formats to standardized WAV PCM16 mono @16kHz
- **Emotion Fusion Engine**: Combines audio-based SER with text-based emotion analysis
- **Deal Review Integration**: Provides comprehensive sales call analysis and scoring

---

## 2. Data Categories

### 2.1 AI/ML Training Data
- **Training Set**: Core dataset for SER model learning and fine-tuning
- **Validation Set**: Used during training for hyperparameter tuning and model selection
- **Test Set**: Benchmarking performance before production deployment
- **Inference/Live Data**: Real-world audio data for production emotion detection

### 2.2 Production Operational Data
- **Audio Input Data**: Sales/support call recordings in various formats
- **Transcription Data**: ASR-generated transcripts with speaker diarization
- **Emotion Analysis Results**: SER predictions with confidence scores
- **Deal Review Metadata**: Client information, sales rep details, call context

### 2.3 System Integration Data
- **API Configuration**: SageMaker endpoint configurations and credentials
- **Audio Processing Parameters**: Format conversion settings and quality thresholds
- **Model Configuration**: HuggingFace model specifications and inference parameters

---

## 3. Data Description

| Data Category | Format | Fields/Schema Required | Sample Size | Source System | Update Frequency |
|---------------|--------|------------------------|-------------|---------------|------------------|
| **Audio Training Data** | .wav, .mp3, .m4a | audio_file, emotion_label, confidence, speaker_id, duration | 10,000+ samples | Call Center DB, Public Datasets | One-time/Quarterly |
| **Sales Call Recordings** | .mp3, .wav, .m4a | audio_data, deal_id, client_name, sales_rep, call_date, duration | 500+ hours | Call Recording System | Daily |
| **Transcription Data** | .json, .txt | transcript_text, segments, speaker_ids, timestamps, language_code | 1,000+ transcripts | ElevenLabs ASR | Real-time |
| **Emotion Labels** | .json, .csv | emotion_label, confidence, audio_features, text_emotion, fused_result | 5,000+ annotations | Manual Annotation, Model Predictions | Weekly |
| **Deal Review Results** | .json | deal_id, overall_score, emotion_analysis, audio_metrics, recommendations | 2,000+ reviews | SQLite Database | Real-time |
| **Model Performance Data** | .json, .csv | accuracy, precision, recall, f1_score, confusion_matrix, drift_metrics | Continuous | SageMaker CloudWatch | Daily |
| **Audio Features** | .json | rms_mean, rms_std, zcr_mean, centroid_mean, embedding_norm | 10,000+ feature vectors | Librosa Processing | Real-time |

---

## 4. Data Quality Requirements

### 4.1 Audio Data Quality
- **Format Compliance**: Support for MP3, WAV, M4A, FLAC formats
- **Audio Quality**: Minimum 16kHz sampling rate, mono channel preferred
- **Duration**: 5 seconds to 2 hours per audio file
- **File Size**: Maximum 5.5MB per SageMaker invocation
- **Noise Handling**: Background noise filtering and audio enhancement

### 4.2 Emotion Label Quality
- **Label Consistency**: Standardized emotion categories (angry, fearful, happy, neutral, surprised, sad, disgust)
- **Confidence Thresholds**: Minimum 0.3 confidence for reliable predictions
- **Annotation Accuracy**: Human-validated labels with inter-annotator agreement >85%
- **Temporal Alignment**: Emotion labels aligned with audio segments

### 4.3 Data Completeness
- **Mandatory Fields**: All required fields must be present (no null values)
- **Schema Validation**: Consistent data structure across all batches
- **Metadata Completeness**: Deal context, speaker information, and timestamps
- **Error Handling**: Graceful fallback for missing or corrupted data

---

## 5. Data Delivery & Access

### 5.1 Delivery Methods
- **SageMaker Endpoint**: Real-time inference via AWS SageMaker Runtime API
- **S3 Storage**: Batch processing and model artifacts storage
- **API Integration**: RESTful endpoints for audio upload and analysis
- **Database Storage**: SQLite for deal reviews and caching

### 5.2 Access Credentials
- **AWS Credentials**: IAM roles with SageMaker and S3 permissions
- **API Keys**: ElevenLabs for ASR, OpenAI/Bedrock for text analysis
- **Environment Variables**: Secure configuration management
- **Endpoint Configuration**: SageMaker endpoint names and regions

### 5.3 Data Flow Architecture
```
Audio Upload → Format Conversion → SageMaker SER → Emotion Fusion → Deal Analysis → Storage
```

---

## 6. Data Usage Across Lifecycle

| Stage | Data Required | Purpose | Owner |
|-------|---------------|---------|-------|
| **Model Development** | Training audio, emotion labels, validation sets | Train and validate SER model | AI/ML Team |
| **Model Deployment** | Model artifacts, endpoint configuration, test data | Deploy to SageMaker endpoint | DevOps Team |
| **Production Inference** | Real-time audio, deal metadata, API requests | Emotion detection and analysis | Production System |
| **Performance Monitoring** | Inference logs, accuracy metrics, drift data | Monitor model performance | AI/ML Team |
| **Model Updates** | New training data, performance feedback, retraining sets | Improve model accuracy | AI/ML Team |

---

## 7. Technical Specifications

### 7.1 Audio Processing Requirements
- **Input Formats**: MP3, WAV, M4A, FLAC
- **Output Format**: WAV PCM16 mono @16kHz
- **Processing Library**: Librosa for audio feature extraction
- **Maximum Payload**: 5.5MB per SageMaker invocation
- **Content Type**: `audio/x-audio` for SageMaker endpoint

### 7.2 Model Specifications
- **Base Model**: `firdhokk/speech-emotion-recognition-with-openai-whisper-large-v3`
- **Task Type**: Audio Classification
- **Framework**: HuggingFace Transformers 4.49.0, PyTorch 2.6.0
- **Python Version**: 3.12
- **Instance Type**: ml.g4dn.xlarge (SageMaker endpoint)

### 7.3 Emotion Categories
- **Primary Emotions**: angry, fearful, happy, neutral, surprised, sad, disgust
- **Fused Emotions**: Distressed, Enthusiastic, Concerned, Professional, Uncertain, Dissatisfied
- **Confidence Scoring**: 0.0 to 1.0 scale
- **Output Format**: JSON with label and confidence score

---

## 8. Data Security & Compliance

### 8.1 Data Protection
- **Encryption**: TLS 1.2+ for data in transit, AES-256 for data at rest
- **Access Control**: IAM roles with principle of least privilege
- **Data Anonymization**: PII removal from training datasets
- **Secure Storage**: AWS S3 with encryption and access logging

### 8.2 Compliance Requirements
- **Data Retention**: 6 months for production data, 2 years for training data
- **Audit Logging**: Comprehensive logging of all data access and processing
- **Privacy Protection**: No storage of raw audio without explicit consent
- **Regional Compliance**: Data processing within specified AWS regions

### 8.3 Security Measures
- **API Authentication**: Secure API keys and token-based authentication
- **Network Security**: VPC configuration for SageMaker endpoints
- **Data Validation**: Input sanitization and format validation
- **Error Handling**: Secure error messages without data leakage

---

## 9. Performance Requirements

### 9.1 Latency Requirements
- **Audio Processing**: <2 seconds for 1-minute audio file
- **SageMaker Inference**: <5 seconds per request
- **End-to-End Processing**: <10 seconds for complete analysis
- **API Response Time**: <15 seconds for full deal review

### 9.2 Throughput Requirements
- **Concurrent Requests**: Support for 10+ simultaneous audio processing
- **Daily Volume**: 100+ audio files per day
- **Peak Load**: 50+ concurrent requests during business hours
- **Scalability**: Auto-scaling SageMaker endpoint based on demand

### 9.3 Accuracy Requirements
- **Emotion Detection**: >80% accuracy on validation set
- **Confidence Calibration**: Well-calibrated confidence scores
- **Model Drift**: <5% performance degradation over time
- **False Positive Rate**: <10% for critical emotion categories

---

## 10. Risks & Dependencies

### 10.1 Technical Risks
- **Risk**: SageMaker endpoint downtime → Service unavailability
- **Mitigation**: Multi-region deployment and fallback mechanisms
- **Risk**: Audio format incompatibility → Processing failures
- **Mitigation**: Robust format conversion and validation

### 10.2 Data Risks
- **Risk**: Poor audio quality → Reduced emotion detection accuracy
- **Mitigation**: Audio preprocessing and quality validation
- **Risk**: Insufficient training data → Model underperformance
- **Mitigation**: Data augmentation and transfer learning

### 10.3 Operational Risks
- **Risk**: High SageMaker costs → Budget overruns
- **Mitigation**: Cost monitoring and auto-scaling policies
- **Risk**: Model drift → Degraded performance over time
- **Mitigation**: Continuous monitoring and retraining pipeline

---

## 11. Acceptance Criteria

### 11.1 Data Quality Criteria
- ✅ All audio files successfully processed through SageMaker endpoint
- ✅ Emotion predictions meet minimum confidence thresholds
- ✅ Data schema validation passes for all input formats
- ✅ Performance metrics meet specified accuracy requirements

### 11.2 Integration Criteria
- ✅ SageMaker endpoint responds within latency requirements
- ✅ API endpoints handle expected load without errors
- ✅ Database operations complete successfully
- ✅ Caching mechanism reduces redundant processing

### 11.3 Monitoring Criteria
- ✅ CloudWatch metrics capture all required performance data
- ✅ Error logging provides sufficient debugging information
- ✅ Model drift detection alerts trigger appropriately
- ✅ Cost monitoring prevents budget overruns

---

## 12. Appendices

### 12.1 Sample Data Schemas

#### Audio Processing Request
```json
{
  "audio_file": "base64_encoded_audio_data",
  "content_type": "audio/mp3",
  "deal_id": "DEAL_001",
  "client_name": "ABC Corporation",
  "sales_rep": "John Smith",
  "call_date": "2025-01-15T10:30:00Z"
}
```

#### SER Model Response
```json
{
  "predictions": [
    {
      "label": "neutral",
      "score": 0.75
    },
    {
      "label": "happy",
      "score": 0.15
    },
    {
      "label": "sad",
      "score": 0.10
    }
  ]
}
```

#### Deal Review Result
```json
{
  "deal_id": "DEAL_001",
  "overall_score": 85,
  "call_emotion": "Professional",
  "emotion_explanation": "Audio analysis indicated neutral emotion with 75% confidence",
  "audio_analysis": {
    "audio_metrics": {
      "total_duration": 1200,
      "talk_time_share": {"agent": 55, "client": 45},
      "long_pauses": {"count": 3, "max_gap": 4.2}
    },
    "ser_prediction": {
      "label": "Professional",
      "confidence": 0.75,
      "model": "sagemaker-ser"
    }
  }
}
```

### 12.2 Environment Configuration
```bash
# Required Environment Variables
AWS_ACCESS_KEY_ID=your_access_key
AWS_SECRET_ACCESS_KEY=your_secret_key
AWS_REGION=us-east-1
SAGEMAKER_SER_ENDPOINT_NAME=whisper-ser-endpoint
OPENAI_API_KEY=your_openai_key
ELEVENLABS_API_KEY=your_elevenlabs_key
```

### 12.3 SageMaker Endpoint Configuration
```python
# Endpoint Configuration
ENDPOINT_NAME = "whisper-ser-endpoint"
MODEL_NAME = "whisper-ser-model"
INSTANCE_TYPE = "ml.g4dn.xlarge"
INITIAL_INSTANCE_COUNT = 1
CONTENT_TYPE = "audio/x-audio"
```

---

**Document Status**: Approved  
**Next Review Date**: March 2025  
**Stakeholders**: AI/ML Team, DevOps Team, Product Management, Client Success Team
