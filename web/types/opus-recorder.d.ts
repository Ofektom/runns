declare module "opus-recorder" {
  type RecorderOptions = {
    encoderPath: string;
    encoderApplication?: number;
    encoderSampleRate?: number;
    numberOfChannels?: number;
    streamPages?: boolean;
    maxFramesPerPage?: number;
  };
  export default class Recorder {
    constructor(options: RecorderOptions);
    static isRecordingSupported(): boolean;
    ondataavailable: (data: Uint8Array) => void;
    onstop: () => void;
    start(): Promise<void>;
    stop(): Promise<void>;
    close(): void;
  }
}
