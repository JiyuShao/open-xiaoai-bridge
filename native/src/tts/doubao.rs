use reqwest::Client;
use serde_json::{json, Value};
use std::time::Duration;
use tokio::io::AsyncBufReadExt;
use tokio::sync::mpsc;
use tokio::sync::oneshot;
use tokio_stream::StreamExt;

const DEFAULT_URL: &str = "https://openspeech.bytedance.com/api/v3/tts/unidirectional";
const REQUEST_TIMEOUT: Duration = Duration::from_secs(60);

#[cfg(test)]
mod tests {
    use super::*;

    fn payload(resource: &str, context: Option<Vec<String>>, emotion: Option<String>) -> Value {
        DoubaoStreamClient::new("test-key".into(), resource.into(), "test-speaker".into())
            .build_payload(
                "很高兴见到你",
                "pcm",
                24000,
                1.0,
                context,
                emotion,
                None,
                None,
            )
    }

    #[test]
    fn vivi_instruction_belongs_to_additions_and_overrides_emotion() {
        let body = payload(
            "seed-tts-2.0",
            Some(vec!["请平静地说".into()]),
            Some("happy".into()),
        );
        let params = &body["req_params"];
        let additions: Value = serde_json::from_str(params["additions"].as_str().unwrap()).unwrap();
        assert_eq!(additions["context_texts"], json!(["请平静地说"]));
        assert!(params.get("context_texts").is_none());
        assert!(params["audio_params"].get("emotion").is_none());
    }

    #[test]
    fn vivi_emotion_alone_gets_a_natural_language_instruction() {
        let body = payload("seed-tts-2.0", None, Some("happy".into()));
        let additions: Value =
            serde_json::from_str(body["req_params"]["additions"].as_str().unwrap()).unwrap();
        assert!(additions["context_texts"][0]
            .as_str()
            .unwrap()
            .contains("happy"));
    }

    #[test]
    fn legacy_voice_keeps_the_emotion_parameter() {
        let body = payload("seed-tts-1.0", None, Some("happy".into()));
        let params = &body["req_params"];
        let additions: Value = serde_json::from_str(params["additions"].as_str().unwrap()).unwrap();
        assert_eq!(params["audio_params"]["emotion"], "happy");
        assert!(additions.get("context_texts").is_none());
    }
}

/// Doubao TTS client
pub struct DoubaoStreamClient {
    api_key: String,
    resource_id: String,
    speaker: String,
    api_url: String,
}

impl DoubaoStreamClient {
    pub fn new(api_key: String, resource_id: String, speaker: String) -> Self {
        Self {
            api_key,
            resource_id,
            speaker,
            api_url: DEFAULT_URL.to_string(),
        }
    }

    fn build_payload(
        &self,
        text: &str,
        format: &str,
        sample_rate: u32,
        speed: f32,
        context_texts: Option<Vec<String>>,
        emotion: Option<String>,
        explicit_language: Option<String>,
        explicit_dialect: Option<String>,
    ) -> Value {
        let mut additions = json!({
            "explicit_language": match explicit_language.as_deref() { Some("zh") | None => "zh-cn", Some(language) => language },
            "disable_markdown_filter": true,
        });
        if let Some(dialect) = explicit_dialect {
            additions["explicit_dialect"] = json!(dialect);
        }
        if self.resource_id == "seed-tts-2.0" {
            let contexts = context_texts.filter(|ctx| !ctx.is_empty()).or_else(|| {
                emotion.as_ref().map(|emo| {
                    vec![format!(
                        "请用明显的{}情绪语气说话，保持自然和当前音量。",
                        emo
                    )]
                })
            });
            if let Some(ctx) = contexts {
                additions["context_texts"] = json!(ctx);
            }
        }

        let mut audio_params = json!({
            "format": format,
            "sample_rate": sample_rate,
            "enable_subtitle": false,
            "speech_rate": ((speed - 1.0) * 100.0).round().clamp(-50.0, 100.0) as i32,
        });

        if self.resource_id != "seed-tts-2.0" {
            if let Some(ref emo) = emotion {
                audio_params["emotion"] = json!(emo);
            }
        }

        let mut req_params = json!({
            "text": text,
            "speaker": self.speaker,
            "audio_params": audio_params,
            "additions": additions.to_string(),
        });

        if self.resource_id == "seed-tts-1.0" {
            req_params["model"] = json!("seed-tts-1.1");
        }

        json!({
            "user": { "uid": "open-xiaoai-bridge" },
            "req_params": req_params,
        })
    }

    /// Parse one JSON line from the API response.
    /// Returns Some(audio_bytes) for data, None for final marker.
    fn parse_line(line: &str) -> Result<Option<Vec<u8>>, String> {
        let data: Value =
            serde_json::from_str(line).map_err(|e| format!("JSON parse error: {}", e))?;

        let code = data.get("code").and_then(|v| v.as_i64()).unwrap_or(0);

        if code == 0 {
            if let Some(b64_data) = data.get("data").and_then(|v| v.as_str()) {
                if !b64_data.is_empty() {
                    let audio_bytes = base64::Engine::decode(
                        &base64::engine::general_purpose::STANDARD,
                        b64_data,
                    )
                    .map_err(|e| format!("Base64 decode error: {}", e))?;
                    return Ok(Some(audio_bytes));
                }
            }
            Ok(Some(Vec::new()))
        } else if code == 20000000 {
            Ok(None)
        } else {
            // 不回传供应商原始消息，避免日志或 API 响应泄露凭据。
            Err(format!("TTS API error code {}", code))
        }
    }

    /// Stream audio chunks via channel (for streaming playback).
    pub async fn stream_audio(
        &self,
        text: &str,
        format: &str,
        sample_rate: u32,
        speed: f32,
        context_texts: Option<Vec<String>>,
        emotion: Option<String>,
        explicit_language: Option<String>,
        explicit_dialect: Option<String>,
        tx: mpsc::Sender<Vec<u8>>,
    ) -> Result<(), String> {
        self.stream_audio_with_ready(
            text,
            format,
            sample_rate,
            speed,
            context_texts,
            emotion,
            explicit_language,
            explicit_dialect,
            tx,
            None,
        )
        .await
    }

    /// Stream audio chunks via channel and notify when the request is accepted.
    pub async fn stream_audio_with_ready(
        &self,
        text: &str,
        format: &str,
        sample_rate: u32,
        speed: f32,
        context_texts: Option<Vec<String>>,
        emotion: Option<String>,
        explicit_language: Option<String>,
        explicit_dialect: Option<String>,
        tx: mpsc::Sender<Vec<u8>>,
        ready_tx: Option<oneshot::Sender<Result<(), String>>>,
    ) -> Result<(), String> {
        crate::pylog!(
            "[TTS] Sending stream request to Doubao: format={}, resource_id={}, speaker={}, text_len={}",
            format,
            self.resource_id,
            self.speaker,
            text.chars().count()
        );

        let client = Client::builder()
            .timeout(REQUEST_TIMEOUT)
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .map_err(|e| format!("Client build error: {}", e))?;

        let payload = self.build_payload(
            text,
            format,
            sample_rate,
            speed,
            context_texts,
            emotion,
            explicit_language,
            explicit_dialect,
        );

        let response = client
            .post(&self.api_url)
            .header("X-Api-Key", &self.api_key)
            .header("X-Api-Request-Id", uuid::Uuid::new_v4().to_string())
            .header("X-Api-Resource-Id", &self.resource_id)
            .header("Content-Type", "application/json")
            .header("Connection", "keep-alive")
            .json(&payload)
            .send()
            .await
            .map_err(|e| format!("HTTP request failed: {}", e))?;

        if !response.status().is_success() {
            let status = response.status();
            if let Some(ready_tx) = ready_tx {
                let _ = ready_tx.send(Err(format!("TTS API returned status {}", status)));
            }
            return Err(format!("TTS API returned status {}", status));
        }

        let byte_stream = response.bytes_stream();
        let stream_reader = tokio_util::io::StreamReader::new(
            byte_stream.map(|r| r.map_err(|e| std::io::Error::new(std::io::ErrorKind::Other, e))),
        );
        let mut lines = tokio::io::BufReader::new(stream_reader).lines();
        let mut ready_tx = ready_tx;

        while let Some(line) = lines
            .next_line()
            .await
            .map_err(|e| format!("Read line error: {}", e))?
        {
            if line.is_empty() {
                continue;
            }
            let parsed_line = match Self::parse_line(&line) {
                Ok(parsed_line) => parsed_line,
                Err(err) => {
                    if let Some(tx_ready) = ready_tx.take() {
                        let _ = tx_ready.send(Err(err.clone()));
                    }
                    return Err(err);
                }
            };

            match parsed_line {
                Some(bytes) if !bytes.is_empty() => {
                    if let Some(tx_ready) = ready_tx.take() {
                        let _ = tx_ready.send(Ok(()));
                    }
                    if tx.send(bytes).await.is_err() {
                        return Ok(());
                    }
                }
                Some(_) => {
                    if let Some(tx_ready) = ready_tx.take() {
                        let _ = tx_ready.send(Ok(()));
                    }
                    continue;
                }
                None => {
                    if let Some(tx_ready) = ready_tx.take() {
                        let _ = tx_ready.send(Ok(()));
                    }
                    break;
                }
            }
        }

        if let Some(tx_ready) = ready_tx.take() {
            let _ = tx_ready.send(Err("TTS synthesis returned empty stream".to_string()));
        }

        Ok(())
    }

    /// Fetch all audio data at once (for non-streaming playback).
    pub async fn fetch_audio(
        &self,
        text: &str,
        format: &str,
        sample_rate: u32,
        speed: f32,
        context_texts: Option<Vec<String>>,
        emotion: Option<String>,
        explicit_language: Option<String>,
        explicit_dialect: Option<String>,
    ) -> Result<Vec<u8>, String> {
        crate::pylog!(
            "[TTS] Sending non-stream request to Doubao: format={}, resource_id={}, speaker={}, text_len={}",
            format,
            self.resource_id,
            self.speaker,
            text.chars().count()
        );

        let client = Client::builder()
            .timeout(REQUEST_TIMEOUT)
            .redirect(reqwest::redirect::Policy::none())
            .build()
            .map_err(|e| format!("Client build error: {}", e))?;

        let payload = self.build_payload(
            text,
            format,
            sample_rate,
            speed,
            context_texts,
            emotion,
            explicit_language,
            explicit_dialect,
        );

        let response = client
            .post(&self.api_url)
            .header("X-Api-Key", &self.api_key)
            .header("X-Api-Request-Id", uuid::Uuid::new_v4().to_string())
            .header("X-Api-Resource-Id", &self.resource_id)
            .header("Content-Type", "application/json")
            .header("Connection", "keep-alive")
            .json(&payload)
            .send()
            .await
            .map_err(|e| format!("HTTP request failed: {}", e))?;

        if !response.status().is_success() {
            let status = response.status();
            return Err(format!("TTS API returned status {}", status));
        }

        let byte_stream = response.bytes_stream();
        let stream_reader = tokio_util::io::StreamReader::new(
            byte_stream.map(|r| r.map_err(|e| std::io::Error::new(std::io::ErrorKind::Other, e))),
        );
        let mut lines = tokio::io::BufReader::new(stream_reader).lines();
        let mut all_data = Vec::new();

        while let Some(line) = lines
            .next_line()
            .await
            .map_err(|e| format!("Read line error: {}", e))?
        {
            if line.is_empty() {
                continue;
            }
            match Self::parse_line(&line)? {
                Some(bytes) if !bytes.is_empty() => {
                    all_data.extend_from_slice(&bytes);
                }
                Some(_) => continue,
                None => break,
            }
        }

        if all_data.is_empty() {
            return Err("TTS synthesis returned empty audio".to_string());
        }

        Ok(all_data)
    }
}
