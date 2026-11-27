//! PCM 排空时间估计，不把合成等待误算为播放，也保留供音停顿后的尾音。

use std::time::Duration;

#[derive(Default)]
pub(super) struct PlaybackTimeline {
    end: Duration,
}

impl PlaybackTimeline {
    pub(super) fn sent(&mut self, bytes: usize, sample_rate: u32, at: Duration) {
        let audio = Duration::from_nanos(
            (bytes as u128 * 1_000_000_000 / (sample_rate as u128 * 2)) as u64,
        );
        self.end = self.end.max(at) + audio;
    }

    pub(super) fn remaining_ms(&self, at: Duration) -> u128 {
        // 向上取整，避免不足一毫秒的尾音被下一次播放器重启截断。
        self.end.saturating_sub(at).as_nanos().div_ceil(1_000_000)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn synthesis_wait_is_not_playback_time() {
        let mut timeline = PlaybackTimeline::default();
        timeline.sent(144_054, 24_000, Duration::from_millis(479));
        assert_eq!(timeline.remaining_ms(Duration::from_millis(1983)), 1498);
        assert_eq!(timeline.remaining_ms(Duration::from_millis(3481)), 0);
    }

    #[test]
    fn underrun_does_not_erase_late_audio() {
        let mut timeline = PlaybackTimeline::default();
        timeline.sent(48_000, 24_000, Duration::from_millis(500));
        timeline.sent(24_000, 24_000, Duration::from_millis(2000));
        assert_eq!(timeline.remaining_ms(Duration::from_millis(2100)), 400);
    }

    #[test]
    fn buffered_chunks_follow_each_other_without_extra_wait() {
        let mut timeline = PlaybackTimeline::default();
        timeline.sent(24_000, 24_000, Duration::from_millis(500));
        timeline.sent(24_000, 24_000, Duration::from_millis(600));
        assert_eq!(timeline.remaining_ms(Duration::from_millis(700)), 800);
        assert_eq!(timeline.remaining_ms(Duration::from_millis(1600)), 0);
    }
}
