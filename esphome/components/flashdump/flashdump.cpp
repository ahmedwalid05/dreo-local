#include "flashdump.h"
#include "esphome/core/log.h"
#include "Arduino.h"

extern "C" {
#include "flash.h"
}

namespace esphome {
namespace flashdump {

static const char *TAG = "flashdump";

// READ-ONLY sparse dump of the full 128 KB tail region (0x1E0000..0x200000):
//   0x1E0000..0x1E0FFF: RF calibration
//   0x1E1000..0x1E2FFF: NET info
//   0x1E3000..0x1FFFFF: Usr Config (factory license CBOR + FlashDB KV40)
// Skips all-0xFF 32-byte chunks and feeds WDT so the dump completes in ~3 s
// with zero dropped log lines. Reconstruct with tools/parse_flashdump.py.
void FlashDumpButton::press_action() {
  const uint32_t BASE = 0x1E0000;
  const uint32_t LEN  = 0x20000;  // 128 KB to end of 2 MB flash

  uint8_t buf[32];
  char hex[65];
  static const char hc[] = "0123456789ABCDEF";
  uint32_t emitted = 0;

  ESP_LOGW(TAG, "DUMPBEGIN base=%06X len=%06X", BASE, LEN);
  for (uint32_t off = 0; off < LEN; off += 32) {
    flash_read((char *)buf, 32, BASE + off);
    bool blank = true;
    for (int i = 0; i < 32; i++) {
      if (buf[i] != 0xFF) {
        blank = false;
        break;
      }
    }
    if (!blank) {
      for (int i = 0; i < 32; i++) {
        hex[i * 2]     = hc[buf[i] >> 4];
        hex[i * 2 + 1] = hc[buf[i] & 0x0F];
      }
      hex[64] = 0;
      ESP_LOGW(TAG, "D:%06X:%s", off, hex);
      emitted++;
      delay(8);  // pace logs so none drop over Wi-Fi/API
    } else if ((off & 0x1FF) == 0) {
      yield();   // feed WDT across blank spans
    }
  }
  ESP_LOGW(TAG, "DUMPEND lines=%u", emitted);
}

void trigger_dump() {
  FlashDumpButton tmp;
  tmp.press();
}

}  // namespace flashdump
}  // namespace esphome
