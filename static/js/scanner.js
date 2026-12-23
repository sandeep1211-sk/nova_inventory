/**
 * Reusable QR scanner helper using html5-qrcode.
 * Requires the html5-qrcode library to be loaded on the page.
 */
window.NovaScanner = class NovaScanner {
  constructor({ elementId, onScan, onError, onAutoStop, fps = 10, qrbox = 250 }) {
    this.elementId = elementId;
    this.onScan = onScan;
    this.onError = onError;
    this.onAutoStop = onAutoStop;
    this.fps = fps;
    this.qrbox = qrbox;
    this.scanner = null;
    this.running = false;
    this.stopping = false;
    this.lastScanText = '';
    this.lastScanAt = 0;
    this.cooldownMs = 1800; // prevent rapid duplicate reads of same QR
  }

  async start() {
    if (this.running) return;
    this.stopping = false;
    if (typeof Html5Qrcode === 'undefined') {
      throw new Error('QR scanner library (html5-qrcode) not loaded. Check internet connection or CDN.');
    }
    this.scanner = new Html5Qrcode(this.elementId);
    const config = { fps: this.fps, qrbox: { width: this.qrbox, height: this.qrbox }, rememberLastUsedCamera: true };
    const onSuccess = async (decodedText) => {
      const text = (decodedText || '').trim();
      if (!text || this.stopping || !this.running) return;
      // Close the camera immediately once a QR code is read
      this.stopping = true;
      await this.stop();
      if (this.onAutoStop) this.onAutoStop();
      if (this.onScan) this.onScan(text);
    };
    const onFailure = (err) => {
      // ignore scan miss errors (normal when no QR in frame)
      if (this.onError) this.onError(err);
    };

    try {
      await this.scanner.start({ facingMode: 'environment' }, config, onSuccess, onFailure);
      this.running = true;
    } catch (err) {
      // fallback: try picking any camera
      try {
        const cameras = await Html5Qrcode.getCameras();
        if (cameras && cameras.length) {
          const cameraId = cameras[cameras.length - 1].id; // often back camera on mobile is last
          await this.scanner.start(cameraId, config, onSuccess, onFailure);
          this.running = true;
          return;
        }
      } catch (e2) {
        // ignore
      }
      this.running = false;
      throw err;
    }
  }

  async stop() {
    if (!this.scanner) return;
    try {
      if (this.running) {
        await this.scanner.stop();
      }
      await this.scanner.clear();
    } catch (e) {
      // ignore stop errors
    }
    this.running = false;
    this.scanner = null;
  }

  isRunning() {
    return this.running;
  }
};
