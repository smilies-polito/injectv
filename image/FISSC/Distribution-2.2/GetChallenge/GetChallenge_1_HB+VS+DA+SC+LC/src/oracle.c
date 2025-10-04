/**************************************************************************/
/*                                                                        */
/*  This file is part of FISSC.                                           */
/*                                                                        */
/*  you can redistribute it and/or modify it under the terms of the GNU   */
/*  Lesser General Public License as published by the Free Software       */
/*  Foundation, version 3.0.                                              */
/*                                                                        */
/*  It is distributed in the hope that it will be useful,                 */
/*  but WITHOUT ANY WARRANTY; without even the implied warranty of        */
/*  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         */
/*  GNU Lesser General Public License for more details.                   */
/*                                                                        */
/*  See the GNU Lesser General Public License version 3.0                 */
/*  for more details (enclosed in the file LICENSE).                      */
/*                                                                        */
/**************************************************************************/

#include "commons.h"
#include "interface.h"
#include "types.h"

extern BOOL g_challengeFlag;
extern UBYTE g_challenge[CHALLENGE_SIZE];
extern UBYTE g_countermeasure;

BOOL oracle()
{
    int diff = 0;
    for (int i = 0; i < CHALLENGE_SIZE && !diff; ++i) {
        diff = INITIAL_VALUE != g_challenge[i];
    }
    
    // The flag is set and the challenge is the same as
    // the initial challenge
    return (g_countermeasure != 1)
      && (g_challengeFlag == BOOL_TRUE)
      && (diff == 0);
}
