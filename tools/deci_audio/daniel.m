// Persistent macOS Daniel renderer. Each line is a JSON [text, optional IPA] pair.
// Reply with a network-order PCM byte count followed by mono 22050 Hz signed LE16 samples.
#import <AVFoundation/AVFoundation.h>
#import <Foundation/Foundation.h>
#import <arpa/inet.h>
#import <math.h>

int main(void) {
    @autoreleasepool {
        AVSpeechSynthesisVoice *voice = [AVSpeechSynthesisVoice voiceWithIdentifier:@"com.apple.voice.compact.en-GB.Daniel"];
        if (!voice || ![voice.language isEqual:@"en-GB"]) return 2;
        AVSpeechSynthesizer *synth = [AVSpeechSynthesizer new];
        char *line = NULL;
        size_t capacity = 0;
        ssize_t size;
        while ((size = getline(&line, &capacity, stdin)) > 0) {
            @autoreleasepool {
                NSData *input = [NSData dataWithBytes:line length:size];
                NSArray *pair = [NSJSONSerialization JSONObjectWithData:input options:0 error:nil];
                if (pair.count != 2) return 3;
                NSMutableAttributedString *utterance = [[NSMutableAttributedString alloc] initWithString:pair[0]];
                if ([pair[1] length]) {
                    [utterance addAttribute:AVSpeechSynthesisIPANotationAttribute value:pair[1]
                                      range:NSMakeRange(0, utterance.length)];
                }
                AVSpeechUtterance *request = [AVSpeechUtterance speechUtteranceWithAttributedString:utterance];
                request.voice = voice;
                // On this Daniel synthesizer 0.40 reproduces the 150 wpm audition's PCM duration.
                request.rate = 0.40;
                NSMutableData *samples = [NSMutableData data];
                __block BOOL done = NO;
                __block BOOL valid = YES;
                [synth writeUtterance:request toBufferCallback:^(AVAudioBuffer *buffer) {
                    AVAudioPCMBuffer *pcm = (AVAudioPCMBuffer *)buffer;
                    @synchronized(samples) {
                        if (pcm.frameLength <= 1) { done = YES; return; }
                        if (pcm.format.sampleRate != 22050 || pcm.format.channelCount != 1) { valid = NO; return; }
                        if (pcm.format.commonFormat == AVAudioPCMFormatInt16) {
                            [samples appendBytes:pcm.int16ChannelData[0] length:pcm.frameLength * 2];
                        } else if (pcm.format.commonFormat == AVAudioPCMFormatFloat32) {
                            const float *values = pcm.floatChannelData[0];
                            for (NSUInteger i = 0; i < pcm.frameLength; i++) {
                                int16_t sample = lrintf(fmaxf(-1, fminf(1, values[i])) * 32767);
                                [samples appendBytes:&sample length:2];
                            }
                        } else valid = NO;
                    }
                }];
                NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:45];
                for (;;) {
                    @synchronized(samples) { if (done) break; }
                    if ([deadline timeIntervalSinceNow] < 0) return 4;
                    [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.002]];
                }
                uint32_t length = htonl(valid ? (uint32_t)samples.length : 0);
                fwrite(&length, sizeof(length), 1, stdout);
                if (valid) fwrite(samples.bytes, 1, samples.length, stdout);
                fflush(stdout);
            }
        }
        free(line);
    }
    return 0;
}
