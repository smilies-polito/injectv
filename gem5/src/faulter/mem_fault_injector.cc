/**
 * @file
 * Implementation of a memory fault injector model.
 * Supports transient faults with random offset, timing, and bit spread.
 * Uses functionalMemoryRead/Write to access memory like getReg/setReg for registers.
 */

#include "faulter/mem_fault_injector.hh"
#include "params/MemFaultInjector.hh"
#include "base/logging.hh"
#include "base/random.hh"
#include "sim/sim_object.hh"
#include "sim/system.hh"
#include <iomanip>
#include <iostream>
#include <memory>
#include <random>
#include <sstream>
#include <stdexcept>
#include <tuple>
#include <vector>
#include "string"

namespace gem5
{
constexpr bool kMemFaultVerboseDebug = true; // TODO: REMOVE THIS AND PRINT. Set false to mute detailed traces

MemFaultInjector::MemFaultInjector(const MemFaultInjectorParams &params)
    : SimObject(params), systemPath(params.system_path)
{
    rng.seed(params.seed); // Seed for random generator
    system = nullptr;

    std::vector<MemoryFault> faultList;

    switch (params.mode) {
        case 1:
            // Precise mode: inject faults at specific addresses
            faultList = preciseFaultListBuilder(
                params.num_faults,
                params.tick_start,
                params.delay,
                params.mem_target,    // Target address
                params.bit_index,
                params.num_bits,
                params.mem_size       // Size of memory access (1, 2, 4, 8)
            );
            break;

        case 0:
            // Random mode: inject faults at random addresses
            faultList = faultListBuilder(
                params.num_faults,
                params.first_delay,
                params.tick_start,
                params.delay,
                params.num_bits,
                params.mem_addr_start,
                params.mem_addr_end
            );
            break;

        default:
            throw std::runtime_error(
                "MemFaultInjector: unexpected mode " + std::to_string(params.mode)
            );
    }

    // Create event objects for each fault
    for (auto &mf : faultList) {
        events.emplace_back(std::make_unique<MemFaultEvent>(this, mf));
    }
}

/**
 * Execute a single memory fault injection.
 * This is the callback that fires when a scheduled fault event occurs.
 */
void MemFaultInjector::executeFault(const MemoryFault &fault)
{
    std::ostringstream msg;
    msg << "Injecting memory fault at tick " << curTick()
        << ": addr=0x" << std::hex << fault.address << std::dec
        << " bit=" << fault.bitIndex
        << " numBits=" << fault.numBitFault
        << " size=" << fault.size;
    std::cout << "[MemFaultInjector] " << msg.str() << std::endl;

    if (fault.numBitFault == 1) {
        flipBit(fault.address, fault.bitIndex, fault.size);
    } else {
        flipMultiBit(fault.address, fault.bitIndex, fault.numBitFault, fault.size);
    }
}

/**
 * Override for startup() executed when the simulation starts.
 * Schedules all fault events in the event queue.
 */
void MemFaultInjector::startup()
{
    if (!system) {
        if (systemPath.empty()) {
            throw std::runtime_error(
                "MemFaultInjector: system_path parameter not provided");
        }

        auto resolver = SimObject::getSimObjectResolver();
        if (!resolver) {
            throw std::runtime_error(
                "MemFaultInjector: SimObject resolver unavailable at startup");
        }

        SimObject *obj = resolver->resolveSimObject(systemPath);
        system = dynamic_cast<System *>(obj);
        if (!system) {
            throw std::runtime_error(
                "MemFaultInjector: failed to resolve system_path '" +
                systemPath + "'");
        }
    }
    
    std::ostringstream msg;
    msg << "MemFaultInjector::startup() - scheduling " << events.size()
        << " fault events";
    std::cout << "[MemFaultInjector] " << msg.str() << std::endl;
    for (auto &event : events) {
        schedule(event.get(), event->fault.tickStart);
    }
}

/**
 * Flip a single bit at a specific memory address.
 *
 * Steps:
 * 1. Read data from memory at address using the system's PortProxy
 * 2. Flip the bit at bitIndex
 * 3. Write the modified data back using the PortProxy
 */
void MemFaultInjector::flipBit(Addr addr, int bitIndex, int size)
{
    if (size <= 0 || size > 8) {
        throw std::out_of_range("Invalid memory access size: must be 1-8 bytes");
    }

    std::vector<uint8_t> data(size, 0);
    system->physProxy.readBlob(addr, data.data(), size);

    if (kMemFaultVerboseDebug) {
        std::ostringstream oss;
        oss << std::hex << std::setfill('0');
        oss << "[flipBit] tick=" << curTick() << " addr=0x" << addr
            << " size=" << size << " -- current data: ";
        for (int i = 0; i < size; i++) {
            oss << std::setw(2) << static_cast<int>(data[i]) << ' ';
        }
        std::cout << "[MemFaultInjector] " << oss.str() << std::endl;
    }

    unsigned int totalBits = size * 8;
    unsigned int moduloIndex = bitIndex % totalBits;
    unsigned int byteIndex = moduloIndex / 8;
    unsigned int bitInByte = moduloIndex % 8;

    if (byteIndex < static_cast<unsigned int>(size)) {
        data[byteIndex] ^= (1U << bitInByte);
    }

    if (kMemFaultVerboseDebug) {
        std::ostringstream oss;
        oss << std::hex << std::setfill('0');
        oss << "[flipBit] tick=" << curTick() << " addr=0x" << addr
            << " -- updated data: ";
        for (int i = 0; i < size; i++) {
            oss << std::setw(2) << static_cast<int>(data[i]) << ' ';
        }
        std::cout << "[MemFaultInjector] " << oss.str() << std::endl;
    }

    system->physProxy.writeBlob(addr, data.data(), size);
    if (kMemFaultVerboseDebug) {
        std::ostringstream msg;
        msg << "[flipBit] tick=" << curTick() << " addr=0x" << std::hex
            << addr << std::dec << " -- writeback complete";
        std::cout << "[MemFaultInjector] " << msg.str() << std::endl;
    }
}

/**
 * Flip multiple consecutive bits at a specific memory address.
 * 
 * This function flips up to numFaults consecutive bits starting from bitIndex.
 * If the bits span multiple bytes, it handles the multi-byte case appropriately.
 */
void MemFaultInjector::flipMultiBit(Addr addr, int bitIndex, int numFaults, int size)
{
    if (numFaults > MAXMEMSIZE) {
        throw std::out_of_range("Max number of bitflips reached");
    }

    if (size <= 0 || size > 8) {
        throw std::out_of_range("Invalid memory access size: must be 1-8 bytes");
    }

    std::vector<uint8_t> data(size, 0);
    system->physProxy.readBlob(addr, data.data(), size);

    if (kMemFaultVerboseDebug) {
        std::ostringstream oss;
        oss << std::hex << std::setfill('0');
        oss << "[flipMultiBit] tick=" << curTick() << " addr=0x" << addr
            << " size=" << size << " -- current data: ";
        for (int i = 0; i < size; i++) {
            oss << std::setw(2) << static_cast<int>(data[i]) << ' ';
        }
        std::cout << "[MemFaultInjector] " << oss.str() << std::endl;
    }

    // Calculate total bits available
    unsigned int totalBits = size * 8;
    int remainingFlips = numFaults;
    int currentBit = bitIndex;

    // Flip bits
    while (remainingFlips > 0) {
        int startPos = currentBit % totalBits;
        int bitsLeftInRange = totalBits - startPos;
        int flipsThisRange = std::min(remainingFlips, bitsLeftInRange);

        // Build mask for bits to flip
        for (int i = 0; i < flipsThisRange; i++) {
            unsigned int bitPos = startPos + i;
            unsigned int byteIndex = bitPos / 8;
            unsigned int bitInByte = bitPos % 8;

            if (byteIndex < size) {
                data[byteIndex] ^= (1U << bitInByte);
            }
        }

        remainingFlips -= flipsThisRange;
        currentBit += flipsThisRange;

        if (remainingFlips > 0) {
            std::ostringstream warn;
            warn << "Flipped bits out of max mem size tick=" << curTick()
                 << " rem=" << remainingFlips;
            std::cout << "[MemFaultInjector] " << warn.str() << std::endl;
        }
    }

    if (kMemFaultVerboseDebug) {
        std::ostringstream oss;
        oss << std::hex << std::setfill('0');
        oss << "[flipMultiBit] tick=" << curTick() << " addr=0x" << addr
            << " -- updated data: ";
        for (int i = 0; i < size; i++) {
            oss << std::setw(2) << static_cast<int>(data[i]) << ' ';
        }
        std::cout << "[MemFaultInjector] " << oss.str() << std::endl;
    }
    system->physProxy.writeBlob(addr, data.data(), size);
    if (kMemFaultVerboseDebug) {
        std::ostringstream msg;
        msg << "[flipMultiBit] tick=" << curTick() << " addr=0x" << std::hex
            << addr << std::dec << " -- writeback complete";
        std::cout << "[MemFaultInjector] " << msg.str() << std::endl;
    }
}

/**
 * Build a list of randomly generated memory faults.
 *
 * Generates a sequence of MemoryFault entries starting at tickStart + firstDelay,
 * spaced by delay ticks. Each fault targets a random address within the specified
 * range and a random bit position.
 */
std::vector<MemoryFault> MemFaultInjector::faultListBuilder(
    int numFaults,
    Tick firstDelay,
    Tick tickStart,
    Tick delay,
    int numBits,
    Addr addrRangeStart,
    Addr addrRangeEnd
)
{
    std::vector<MemoryFault> faults;

    if (addrRangeEnd <= addrRangeStart) {
        throw std::invalid_argument("Memory address range invalid: end <= start");
    }

    Tick currentTick = tickStart + firstDelay;
    std::uniform_int_distribution<Addr> addrDist(addrRangeStart, addrRangeEnd - 1);
    std::uniform_int_distribution<int> bitDist(0, MAXMEMSIZE - 1);
    std::uniform_int_distribution<int> sizeDist(1, 4); // Random size: 1, 2, 4 bytes

    for (int i = 0; i < numFaults; ++i) {
        MemoryFault mf;
        mf.tickStart = currentTick;
        mf.address = addrDist(rng);
        mf.bitIndex = bitDist(rng);
        mf.numBitFault = numBits;
        mf.size = sizeDist(rng);

        std::ostringstream msg;
        msg << "Generated random fault: " << mf.toString();
        std::cout << "[MemFaultInjector] " << msg.str() << std::endl;
        faults.push_back(mf);
        currentTick += delay;
    }

    return faults;
}

/**
 * Build a list of precise memory faults at specific addresses.
 *
 * Constructs a vector of MemoryFault objects, each targeting a specific
 * address and bit index. Faults are spaced by delay ticks starting from tickStart.
 */
std::vector<MemoryFault> MemFaultInjector::preciseFaultListBuilder(
    int numFaults,
    Tick tickStart,
    Tick delay,
    Addr targetAddr,
    int bitIndex,
    int numBits,
    int size
)
{
    std::vector<MemoryFault> faults;

    Tick currentTick = tickStart;

    for (int i = 0; i < numFaults; i++) {
        MemoryFault mf;
        mf.tickStart = currentTick;
        mf.address = targetAddr;
        mf.bitIndex = bitIndex;
        mf.numBitFault = numBits;
        mf.size = size;

        std::ostringstream msg;
        msg << "Generated precise fault: " << mf.toString();
        std::cout << "[MemFaultInjector] " << msg.str() << std::endl;
        faults.push_back(mf);
        currentTick += delay;
    }

    return faults;
}

} // namespace gem5
