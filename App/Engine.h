#import <Foundation/Foundation.h>

/// Starts the routing engine (Python, in this process) and its server on 127.0.0.1. Slow; call once, off the main thread.
/// `data`: the city inside the app; `folder`: writable, holds what is yours. Returns what went wrong, or nil.
NSString *_Nullable EngineStart(NSString *_Nonnull data, NSString *_Nonnull folder, NSString *_Nonnull cache);

/// Makes sure the server still answers: iOS may close its socket while the app is asleep.
void EngineServe(void);
