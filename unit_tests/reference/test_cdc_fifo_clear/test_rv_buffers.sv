////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	input logic clk_a,
	input logic rst_a,
	input logic clk_b,
	input logic rst_b,
	output logic i_ready,
	input logic i_valid,
	input logic [15:0] i_data,

	input logic o_ready,
	output logic o_valid,
	output logic [15:0] o_data,

	input logic clear,
	output logic almost_full,
	output logic almost_empty
);

	CdcFifo dut (
		.input_port_ready(i_ready),
		.input_port_valid(i_valid),
		.input_port_data(i_data),

		.output_port_ready(o_ready),
		.output_port_valid(o_valid),
		.output_port_data(o_data),

		.input_clock_port(clk_a),
		.input_reset_port(rst_a),
		.output_clock_port(clk_b),
		.output_reset_port(rst_b),
		.clear(clear),
		.almost_full(almost_full),
		.almost_empty(almost_empty)
	);

endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcFifo
////////////////////////////////////////////////////////////////////////////////
module CdcFifo (
	output logic input_port_ready,
	input logic input_port_valid,
	input logic [15:0] input_port_data,

	input logic output_port_ready,
	output logic output_port_valid,
	output logic [15:0] output_port_data,

	input logic input_clock_port,
	input logic input_reset_port,
	input logic output_clock_port,
	input logic output_reset_port,
	input logic clear,
	output logic almost_full,
	output logic almost_empty
);

	logic [15:0] input_data_data;
	logic push;
	logic pop;
	logic clear_acknowledge;
	logic u11_output_port;
	logic u12_output_port;
	logic pop_counter_cleared;
	logic want_clear;
	logic idle;
	logic clear_request;
	logic clear_pending;
	logic output_clearing;
	logic next_full;
	logic next_empty;
	logic full;
	logic empty;
	logic signed [4:0] u33_output_port;
	logic next_almost_full;
	logic signed [4:0] u39_output_port;
	logic next_almost_empty;
	logic [3:0] next_pop_count;
	logic [3:0] pop_counter_input_count;
	logic [3:0] pop_count_seen;
	logic [3:0] next_push_count;
	logic [3:0] push_counter_input_count;
	logic [3:0] push_count_seen;
	logic input_clearing;
	logic acknowledge_seen;
	logic [15:0] output_data_data;

	assign input_port_ready =  ~ full;
	assign output_port_valid =  ~ empty;
	assign push =  ~ full & input_port_valid;
	assign pop =  ~ empty & output_port_ready;
	always_ff @(posedge input_clock_port) clear_acknowledge <= input_reset_port ? 1'h0 : input_clearing;
	assign want_clear = clear | clear_pending;
	assign idle =  ~ clear_request &  ~ acknowledge_seen;
	always_ff @(posedge output_clock_port) pop_counter_cleared <= output_reset_port ? 1'h0 : acknowledge_seen;
	always_ff @(posedge output_clock_port) clear_request <= output_reset_port ? 1'h0 : clear_request ?  ~ pop_counter_cleared : want_clear & idle;
	always_ff @(posedge output_clock_port) clear_pending <= output_reset_port ? 1'h0 : want_clear &  ~ clear_request & acknowledge_seen;
	assign output_clearing = want_clear | clear_request | acknowledge_seen;
	assign next_full = next_push_count == (pop_count_seen ^ 4'h8) | input_clearing;
	always_ff @(posedge input_clock_port) full <= input_reset_port ? 1'h0 : next_full;
	assign next_empty = next_pop_count == push_count_seen | output_clearing;
	always @(posedge output_clock_port) empty <= output_reset_port ? 1'h1 : next_empty;
	initial empty <= 1'h1;
	assign next_almost_full = u33_output_port[3:0] >= 3'h6 | input_clearing;
	always_ff @(posedge input_clock_port) almost_full <= input_reset_port ? 1'h0 : next_almost_full;
	assign next_almost_empty = u39_output_port[3:0] <= 1'h1 | output_clearing;
	always @(posedge output_clock_port) almost_empty <= output_reset_port ? 1'h1 : next_almost_empty;
	initial almost_empty <= 1'h1;

	CdcCounter pop_counter (
		.increment(pop),
		.input_count(pop_counter_input_count),
		.next_input_count(next_pop_count),
		.output_count(pop_count_seen),
		.input_clock_port(output_clock_port),
		.input_reset_port(u12_output_port),
		.output_clock_port(input_clock_port),
		.output_reset_port(input_reset_port)
	);

	CdcCounter_2 push_counter (
		.increment(push),
		.input_count(push_counter_input_count),
		.next_input_count(next_push_count),
		.output_count(push_count_seen),
		.input_clock_port(input_clock_port),
		.input_reset_port(u11_output_port),
		.output_clock_port(output_clock_port),
		.output_reset_port(output_reset_port)
	);

	CdcReg_2 clear_request_sync (
		.input_port(clear_request),
		.output_port(input_clearing),
		.clock_port(input_clock_port),
		.reset_port(input_reset_port)
	);

	CdcReg_2 clear_acknowledge_sync (
		.input_port(clear_acknowledge),
		.output_port(acknowledge_seen),
		.clock_port(output_clock_port),
		.reset_port(output_reset_port)
	);

	Memory buffer_mem (
		.port1_addr(push_counter_input_count[2:0]),
		.port1_clk(input_clock_port),
		.port2_addr(next_pop_count[2:0]),
		.port2_clk(output_clock_port),
		.port1_data_in_data(input_port_data),

		.port1_write_en(push),
		.port2_data_out_data(output_data_data)
	);

	assign input_data_data = input_port_data;
	assign u11_output_port = input_reset_port | input_clearing;
	assign u12_output_port = output_reset_port | acknowledge_seen;
	assign u33_output_port = $signed({1'b0, next_push_count}) - $signed({1'b0, pop_count_seen}) + 5'sb0;
	assign u39_output_port = $signed({1'b0, push_count_seen}) - $signed({1'b0, next_pop_count}) + 5'sb0;
	assign output_port_data = output_data_data;
endmodule


////////////////////////////////////////////////////////////////////////////////
// Memory
////////////////////////////////////////////////////////////////////////////////
module Memory (
	input logic [2:0] port1_addr,
	input logic port1_clk,
	input logic [2:0] port2_addr,
	input logic port2_clk,
	input logic [15:0] port1_data_in_data,
	input logic port1_write_en,
	output logic [15:0] port2_data_out_data
);

	logic [15:0] real_mem_port2_data_out;

	reg [15:0] mem [0:7];

	always @(posedge port1_clk) begin
		if (port1_write_en) begin
			mem[port1_addr] <= {port1_data_in_data};
		end
	end

	always @(posedge port2_clk) begin
		real_mem_port2_data_out <= mem[port2_addr];
	end

	assign {port2_data_out_data} = real_mem_port2_data_out;

endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcCounter_2
////////////////////////////////////////////////////////////////////////////////
module CdcCounter_2 (
	input logic increment,
	output logic [3:0] input_count,
	output logic [3:0] next_input_count,
	output logic [3:0] output_count,
	input logic input_clock_port,
	input logic input_reset_port,
	input logic output_clock_port,
	input logic output_reset_port
);

	logic [4:0] u_output_port;
	logic [3:0] next_count;
	logic [3:0] count;
	logic [3:0] input_gray;
	logic [3:0] output_gray;

	assign next_count = increment ? u_output_port[3:0] : count;
	always_ff @(posedge input_clock_port) count <= input_reset_port ? 4'h0 : next_count;
	always_ff @(posedge input_clock_port) input_gray <= input_reset_port ? 4'h0 : next_count ^ {next_count >> 1'h1};
	assign output_count = {output_gray[3], output_gray[3] ^ output_gray[2], output_gray[3] ^ output_gray[2] ^ output_gray[1], output_gray[3] ^ output_gray[2] ^ output_gray[1] ^ output_gray[0]};

	CdcReg sync (
		.input_port(input_gray),
		.output_port(output_gray),
		.clock_port(output_clock_port),
		.reset_port(output_reset_port)
	);

	assign u_output_port = count + 1'h1 + 5'b0;
	assign next_input_count = next_count;
	assign input_count = count;
endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcCounter
////////////////////////////////////////////////////////////////////////////////
module CdcCounter (
	input logic increment,
	output logic [3:0] input_count,
	output logic [3:0] next_input_count,
	output logic [3:0] output_count,
	input logic input_clock_port,
	input logic input_reset_port,
	input logic output_clock_port,
	input logic output_reset_port
);

	logic [4:0] u_output_port;
	logic [3:0] next_count;
	logic [3:0] count;
	logic [3:0] input_gray;
	logic [3:0] output_gray;

	assign next_count = increment ? u_output_port[3:0] : count;
	always_ff @(posedge input_clock_port) count <= input_reset_port ? 4'h0 : next_count;
	always_ff @(posedge input_clock_port) input_gray <= input_reset_port ? 4'h0 : next_count ^ {next_count >> 1'h1};
	assign output_count = {output_gray[3], output_gray[3] ^ output_gray[2], output_gray[3] ^ output_gray[2] ^ output_gray[1], output_gray[3] ^ output_gray[2] ^ output_gray[1] ^ output_gray[0]};

	CdcReg sync (
		.input_port(input_gray),
		.output_port(output_gray),
		.clock_port(output_clock_port),
		.reset_port(output_reset_port)
	);

	assign u_output_port = count + 1'h1 + 5'b0;
	assign next_input_count = next_count;
	assign input_count = count;
endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcReg_2
////////////////////////////////////////////////////////////////////////////////
module CdcReg_2 (
	input logic input_port,
	output logic output_port,
	input logic clock_port,
	input logic reset_port
);

	logic stage_1;
	logic stage_2;

	always_ff @(posedge clock_port) stage_1 <= reset_port ? 1'h0 : input_port;
	always_ff @(posedge clock_port) stage_2 <= reset_port ? 1'h0 : stage_1;

	assign output_port = stage_2;
endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcReg
////////////////////////////////////////////////////////////////////////////////
module CdcReg (
	input logic [3:0] input_port,
	output logic [3:0] output_port,
	input logic clock_port,
	input logic reset_port
);

	logic [3:0] stage_1;
	logic [3:0] stage_2;

	always_ff @(posedge clock_port) stage_1 <= reset_port ? 4'h0 : input_port;
	always_ff @(posedge clock_port) stage_2 <= reset_port ? 4'h0 : stage_1;

	assign output_port = stage_2;
endmodule


