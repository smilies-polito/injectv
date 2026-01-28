/** @file
 * Declaration of a memory fault injector model 
 * Transient faults with random offset, random timing, random spread
 * Works analogously to FaultInjector but for memory instead of registers
 * Uses the owning System's PortProxy to perform functional memory accesses
 */

#ifndef __MEM_FAULT_INJECTOR_HH__
#define __MEM_FAULT_INJECTOR_HH__

#include "params/SimObject.hh"
#include "params/MemFaultInjector.hh"
#include "sim/eventq.hh"
#include "sim/sim_object.hh"
#include "sim/system.hh"
#include <memory>
#include <random>
#include <sstream>
#include <string>
#include <vector>

namespace gem5
{

class MemFaultInjector;
class System;

/** Structure to represent a single memory fault */
struct MemoryFault {
    Addr address;           // Target memory address
    int numBitFault;        // Number of bits to fault
    Tick tickStart;         // Tick when fault should be injected
    int bitIndex;           // Index of first bit to flip
    int size;               // Size of the data to access (1, 2, 4, 8 bytes)

    std::string toString() const {
        std::stringstream ss;
        ss << "MemoryFault("
           << "address=0x" << std::hex << address << std::dec
           << ", numBitFault=" << numBitFault
           << ", tickStart=" << tickStart
           << ", bitIndex=" << bitIndex
           << ", size=" << size << ")";
        return ss.str();
    }
};

constexpr int MAXMEMSIZE = 64; // Maximum number of bits we'll fault at once

class MemFaultInjector : public gem5::SimObject
{
  public:
    MemFaultInjector(const MemFaultInjectorParams &params);

    /** Flip a single bit at given address and bit index */
    void flipBit(Addr addr, int bitIndex, int size);
    
    /** Flip multiple consecutive bits at given address */
    void flipMultiBit(Addr addr, int bitIndex, int numFaults, int size);
    
    /** Called when simulation starts to schedule fault events */
    void startup() override;
    
    /** Execute a fault injection at a specific address */
    void executeFault(const MemoryFault &fault);

  private:
    MemoryFault fault;
    System *system; // Owning system for physical memory access (retrieved at startup)
        std::string systemPath; // Path used to resolve the owning system later

    double precision = 0.0;
    std::mt19937_64 rng;

    /** Event triggered by event queue to inject fault */
    struct MemFaultEvent : public Event
    {
        MemFaultInjector *parent;
        MemoryFault fault;

        MemFaultEvent(MemFaultInjector *p, const MemoryFault &f)
            : parent(p), fault(f) {}

        void process() override {
            parent->executeFault(fault);
        }
    };
    
    std::vector<std::unique_ptr<MemFaultEvent>> events;

    /** Build list of random memory faults */
    std::vector<MemoryFault> faultListBuilder(
        int numFaults,
        Tick firstDelay,
        Tick tickStart,
        Tick delay,
        int numBits,
        Addr addrRangeStart,
        Addr addrRangeEnd
    );

    /** Build list of precise memory faults at specific addresses */
    std::vector<MemoryFault> preciseFaultListBuilder(
        int numFaults,
        Tick tickStart,
        Tick delay,
        Addr targetAddr,
        int bitIndex,
        int numBits,
        int size
    );
};

} // namespace gem5

#endif // __MEM_FAULT_INJECTOR_HH__