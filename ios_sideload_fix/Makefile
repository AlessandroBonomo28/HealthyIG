ARCHS = arm64
TARGET = iphone:clang:latest:15.0

include $(THEOS)/makefiles/common.mk

LIBRARY_NAME = HealthyIGSideloadFix

HealthyIGSideloadFix_FILES = HealthyIGSideloadFix.m
HealthyIGSideloadFix_FRAMEWORKS = Foundation Security
HealthyIGSideloadFix_CFLAGS = -fobjc-arc
HealthyIGSideloadFix_INSTALL_PATH = @executable_path/Frameworks

include $(THEOS_MAKE_PATH)/library.mk
