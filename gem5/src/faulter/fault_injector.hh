/** @file
 * Declaration of a fault injector model 
 * Transient faults with random offset random timing random spread
 * Precise fault for instruction skip -> bit flip for NOP
 */

#ifndef __FAULT_INJECTOR_HH__
#define __FAULT_INJECTOR_HH__

#include "params/SimObject.hh"
#include "params/FaultInjector.hh"
#include "sim/eventq.hh"
#include "sim/sim_object.hh"
#include "cpu/thread_context.hh"
#include <memory>
#include <random>
#include <string>
#include "arch/riscv/regs/int.hh"
#include "arch/riscv/regs/float.hh"
#include "cpu/base.hh"

namespace gem5{

class FaultInjector;	
struct RegisterFault {
	//For now transient fault
	RegId regNumberTarget; //fault target register
	int numBitFault; //Number of bits to fault -> random ??
	Tick tickStart;
	int bitIndex;
	std::string regClassName;

	std::string toString() const {
		std::stringstream ss;
		ss << "RegisterFault("
		<< "regNumberTarget=" << this->regNumberTarget
		<< ", numBitFault=" << this->numBitFault
		<< ", tickStart=" << this->tickStart
		<< ", bitIndex=" << this->bitIndex
		<< ", regClassName=\"" << this->regClassName << "\")";
        return ss.str();
    }

};

struct FaultObject {
	//Placeholder need to figure out if i can reuse RegisterFault for mode 2
};

/* struct FaultInjectorParams : public SimObjectParams
*{
*	int num_faults;
*	Tick first_delay;
*	Tick tick_start;
*	Tick delay;
*	int num_bits;
*	FaultInjector * create() const;
*	int seed;
*}; 
*/
constexpr int MAXNUMREGS = gem5::RiscvISA::intRegClass.numRegs() + gem5::RiscvISA::floatRegClass.numRegs();

constexpr int MAXREGSIZE  = sizeof(gem5::RegVal) * 8;
class FaultInjector : public gem5::SimObject
{

	public:
		enum class Mode { Random, Precise }; //To specify mode -> different init functions  //TODO remove

		FaultInjector(const FaultInjectorParams &params);

		void initRandFaulter(ThreadContext *ctx); //Random mode TODO refactor and add 
		void initPreciseFaulter(const FaultObject & obj, double precision, ThreadContext *ctx);//Precise mode TODO add

		void flipBit(RegId idx, std::string regClass, int bitIndex);
		void flipMultiBit(gem5::RegId idx, int bitIndex, int numFaults);

		void startup() override; //needed for event processing callled when sym start
		void executeFault(const RegisterFault &fault);
	
	private: 
		Mode mode;
		RegisterFault fault;
		ThreadContext *ctx; //Context for fault injection
		//EventFunctionWrapper faultEvent;

		FaultObject faultObj;
		double precision = 0.0;
		
		void ensureMode(Mode expected); //Embed or just use this ?
		
		std::mt19937_64 rng;
		
		struct FaultEvent : public Event
		{
			FaultInjector *parent;
			RegisterFault fault;

			FaultEvent(FaultInjector *p, const RegisterFault &f)
				: parent(p), fault(f) {}

			void process() override {
				parent->executeFault(fault);
			}
		};
		std::vector<std::unique_ptr<FaultEvent>> events;

		std::vector<RegisterFault> faultListBuilder(int numFaults,
                                            Tick firstDelay,
                                            Tick tickStart,
                                            Tick delay,
                                            int numBits);
		std::vector<RegisterFault> preciseFaultListBuilder(int numFaults, 
						     Tick tickStart, 
						     Tick delay, 
						     std::string regTarget, 
						     int bitIndex, 
						     int numBits);

		
};
}
#endif //__FAULT_INJECTOR_HH__
