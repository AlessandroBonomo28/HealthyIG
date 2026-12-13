/*
 * HealthyIGSideloadFix.m
 *
 * Fixes the iOS force-quit logout / cache wipe issue (HealthyIG Issue #7) and
 * prevents false expired TestFlight beta alerts on sideloaded Instagram IPAs.
 *
 * Based on opa334/IGSideloadFix (Copyright (c) 2022 Lars Fröder, MIT License).
 * Only swizzles stable Objective-C SDK and system selectors so it works across
 * Instagram versions without version-specific Swift hooks.
 */

#import <Foundation/Foundation.h>
#import <Security/Security.h>
#import <objc/runtime.h>

static NSString *HealthyIGKeychainAccessGroup;
static NSString *HealthyIGTeamIdentifier;
static NSURL *HealthyIGFakeGroupContainerURL;
static NSURL *(*HealthyIGOriginalAppStoreReceiptURL)(id, SEL);
static NSURL *(*HealthyIGOriginalGroupContainer)(id, SEL, NSString *);

static void HealthyIGEnsureDirectory(NSURL *url)
{
    [[NSFileManager defaultManager] createDirectoryAtURL:url
                             withIntermediateDirectories:YES
                                              attributes:nil
                                                   error:nil];
}

static NSURL *HealthyIGGroupContainer(
    NSFileManager *self,
    SEL selector,
    NSString *groupIdentifier)
{
    if (groupIdentifier.length == 0) {
        return nil;
    }

    if (HealthyIGOriginalGroupContainer != NULL) {
        NSURL *url = HealthyIGOriginalGroupContainer(self, selector, groupIdentifier);
        if (url != nil) {
            return url;
        }

        if (HealthyIGTeamIdentifier.length > 0
            && ![groupIdentifier hasSuffix:HealthyIGTeamIdentifier]) {
            NSString *signedGroup = [groupIdentifier
                stringByAppendingFormat:@".%@", HealthyIGTeamIdentifier];
            url = HealthyIGOriginalGroupContainer(self, selector, signedGroup);
            if (url != nil) {
                return url;
            }
        }
    }

    NSURL *fallbackURL = [HealthyIGFakeGroupContainerURL
        URLByAppendingPathComponent:groupIdentifier
                        isDirectory:YES];
    HealthyIGEnsureDirectory(fallbackURL);
    HealthyIGEnsureDirectory([fallbackURL URLByAppendingPathComponent:@"Library"
                                                          isDirectory:YES]);
    HealthyIGEnsureDirectory([fallbackURL URLByAppendingPathComponent:@"Library/Caches"
                                                          isDirectory:YES]);
    return fallbackURL;
}

static NSString *HealthyIGAccessGroup(__unused id self, __unused SEL selector)
{
    return HealthyIGKeychainAccessGroup;
}

static NSURL *HealthyIGAppStoreReceiptURL(NSBundle *bundle, SEL selector)
{
    NSURL *url = HealthyIGOriginalAppStoreReceiptURL(bundle, selector);
    if (bundle == [NSBundle mainBundle]
        && [url.lastPathComponent isEqualToString:@"sandboxReceipt"]) {
        return [[url URLByDeletingLastPathComponent]
            URLByAppendingPathComponent:@"receipt"];
    }
    return url;
}

static NSString *HealthyIGDiscoverKeychainAccessGroup(void)
{
    NSDictionary *query = @{
        (__bridge id)kSecClass : (__bridge id)kSecClassGenericPassword,
        (__bridge id)kSecAttrAccount : @"HealthyIGAccessGroupProbe",
        (__bridge id)kSecAttrService : @"HealthyIGSideloadFix",
        (__bridge id)kSecReturnAttributes : @YES,
    };

    CFTypeRef result = NULL;
    OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)query, &result);
    if (status == errSecItemNotFound) {
        status = SecItemAdd((__bridge CFDictionaryRef)query, &result);
    }
    if (status != errSecSuccess || result == NULL) {
        if (result != NULL) {
            CFRelease(result);
        }
        return nil;
    }

    NSDictionary *attributes = CFBridgingRelease(result);
    return attributes[(__bridge id)kSecAttrAccessGroup];
}

static IMP HealthyIGSwizzleMethod(Class targetClass, SEL selector, IMP replacement)
{
    if (targetClass == Nil) {
        return NULL;
    }
    Method method = class_getInstanceMethod(targetClass, selector);
    if (method == NULL) {
        return NULL;
    }
    return method_setImplementation(method, replacement);
}

__attribute__((constructor))
static void HealthyIGInitializeSideloadFix(void)
{
    @autoreleasepool {
        HealthyIGFakeGroupContainerURL = [NSURL
            fileURLWithPath:[NSHomeDirectory()
                stringByAppendingPathComponent:@"Documents/FakeGroupContainers"]
            isDirectory:YES];
        HealthyIGEnsureDirectory(HealthyIGFakeGroupContainerURL);

        HealthyIGKeychainAccessGroup = HealthyIGDiscoverKeychainAccessGroup();
        if (HealthyIGKeychainAccessGroup != nil) {
            HealthyIGTeamIdentifier =
                [HealthyIGKeychainAccessGroup componentsSeparatedByString:@"."]
                    .firstObject;
            SEL accessGroupSel = @selector(accessGroup);
            HealthyIGSwizzleMethod(
                objc_getClass("FBSDKKeychainStore"),
                accessGroupSel,
                (IMP)HealthyIGAccessGroup);
            HealthyIGSwizzleMethod(
                objc_getClass("FBKeychainItemController"),
                accessGroupSel,
                (IMP)HealthyIGAccessGroup);
            HealthyIGSwizzleMethod(
                objc_getClass("UICKeyChainStore"),
                accessGroupSel,
                (IMP)HealthyIGAccessGroup);
        }

        HealthyIGOriginalGroupContainer =
            (NSURL *(*)(id, SEL, NSString *))HealthyIGSwizzleMethod(
                [NSFileManager class],
                @selector(containerURLForSecurityApplicationGroupIdentifier:),
                (IMP)HealthyIGGroupContainer);

        BOOL isAppExtension = [[NSBundle mainBundle].bundlePath.pathExtension
            isEqualToString:@"appex"];
        if (!isAppExtension) {
            HealthyIGOriginalAppStoreReceiptURL =
                (NSURL *(*)(id, SEL))HealthyIGSwizzleMethod(
                    [NSBundle class],
                    @selector(appStoreReceiptURL),
                    (IMP)HealthyIGAppStoreReceiptURL);
        }
    }
}
