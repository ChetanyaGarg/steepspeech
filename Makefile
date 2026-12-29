TINYASR_DIR ?= /home/chetanya/test/telegram/tinyasr
CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -I$(TINYASR_DIR)/include
LDFLAGS ?= $(TINYASR_DIR)/target/release/libtinyasr.a -lm -lpthread -ldl

TARGET := bin/steepspeech-engine
SRC := engine/steepspeech_engine.c

.PHONY: all clean

all: $(TARGET)

$(TARGET): $(SRC) $(TINYASR_DIR)/target/release/libtinyasr.a
	@mkdir -p bin
	$(CC) $(CFLAGS) -o $@ $(SRC) $(LDFLAGS)

clean:
	rm -rf bin
