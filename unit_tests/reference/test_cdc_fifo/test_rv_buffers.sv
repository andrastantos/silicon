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
	input logic [7:0] i_data,

	input logic o_ready,
	output logic o_valid,
	output logic [7:0] o_data,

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
	input logic [7:0] input_port_data,

	input logic output_port_ready,
	output logic output_port_valid,
	output logic [7:0] output_port_data,

	input logic input_clock_port,
	input logic input_reset_port,
	input logic output_clock_port,
	input logic output_reset_port,
	output logic almost_full,
	output logic almost_empty
);

	logic [7:0] input_data_data;
	logic push;
	logic pop;
	logic next_full;
	logic next_empty;
	logic full;
	logic empty;
	logic signed [5:0] u13_output_port;
	logic next_almost_full;
	logic signed [5:0] u18_output_port;
	logic next_almost_empty;
	logic [4:0] next_pop_count;
	logic [4:0] pop_counter_input_count;
	logic [4:0] pop_count_seen;
	logic [4:0] next_push_count;
	logic [4:0] push_counter_input_count;
	logic [4:0] push_count_seen;
	logic [7:0] output_data_data;

	assign input_port_ready =  ~ full;
	assign output_port_valid =  ~ empty;
	assign push =  ~ full & input_port_valid;
	assign pop =  ~ empty & output_port_ready;
	assign next_full = next_push_count == (pop_count_seen ^ 5'h10);
	always_ff @(posedge input_clock_port) full <= input_reset_port ? 1'h0 : next_full;
	assign next_empty = next_pop_count == push_count_seen;
	always @(posedge output_clock_port) empty <= output_reset_port ? 1'h1 : next_empty;
	initial empty <= 1'h1;
	assign next_almost_full = u13_output_port[4:0] >= 4'he;
	always_ff @(posedge input_clock_port) almost_full <= input_reset_port ? 1'h0 : next_almost_full;
	assign next_almost_empty = u18_output_port[4:0] <= 1'h1;
	always @(posedge output_clock_port) almost_empty <= output_reset_port ? 1'h1 : next_almost_empty;
	initial almost_empty <= 1'h1;

	CdcCounter pop_counter (
		.increment(pop),
		.input_count(pop_counter_input_count),
		.next_input_count(next_pop_count),
		.output_count(pop_count_seen),
		.input_clock_port(output_clock_port),
		.input_reset_port(output_reset_port),
		.output_clock_port(input_clock_port),
		.output_reset_port(input_reset_port)
	);

	CdcCounter_2 push_counter (
		.increment(push),
		.input_count(push_counter_input_count),
		.next_input_count(next_push_count),
		.output_count(push_count_seen),
		.input_clock_port(input_clock_port),
		.input_reset_port(input_reset_port),
		.output_clock_port(output_clock_port),
		.output_reset_port(output_reset_port)
	);

	Memory buffer_mem (
		.port1_addr(push_counter_input_count[3:0]),
		.port1_clk(input_clock_port),
		.port2_addr(next_pop_count[3:0]),
		.port2_clk(output_clock_port),
		.port1_data_in_data(input_port_data),

		.port1_write_en(push),
		.port2_data_out_data(output_data_data)
	);

	assign input_data_data = input_port_data;
	assign u13_output_port = $signed({1'b0, next_push_count}) - $signed({1'b0, pop_count_seen}) + 6'sb0;
	assign u18_output_port = $signed({1'b0, push_count_seen}) - $signed({1'b0, next_pop_count}) + 6'sb0;
	assign output_port_data = output_data_data;
endmodule


////////////////////////////////////////////////////////////////////////////////
// Memory
////////////////////////////////////////////////////////////////////////////////
module Memory (
	input logic [3:0] port1_addr,
	input logic port1_clk,
	input logic [3:0] port2_addr,
	input logic port2_clk,
	input logic [7:0] port1_data_in_data,
	input logic port1_write_en,
	output logic [7:0] port2_data_out_data
);

	logic [7:0] real_mem_port2_data_out;

	reg [7:0] mem [0:15];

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
	output logic [4:0] input_count,
	output logic [4:0] next_input_count,
	output logic [4:0] output_count,
	input logic input_clock_port,
	input logic input_reset_port,
	input logic output_clock_port,
	input logic output_reset_port
);

	logic [5:0] u_output_port;
	logic [4:0] next_count;
	logic [4:0] count;
	logic [4:0] input_gray;
	logic [4:0] output_gray;

	assign next_count = increment ? u_output_port[4:0] : count;
	always_ff @(posedge input_clock_port) count <= input_reset_port ? 5'h0 : next_count;
	always_ff @(posedge input_clock_port) input_gray <= input_reset_port ? 5'h0 : next_count ^ {next_count >> 1'h1};
	assign output_count = {output_gray[4], output_gray[4] ^ output_gray[3], output_gray[4] ^ output_gray[3] ^ output_gray[2], output_gray[4] ^ output_gray[3] ^ output_gray[2] ^ output_gray[1], output_gray[4] ^ output_gray[3] ^ output_gray[2] ^ output_gray[1] ^ output_gray[0]};

	CdcReg sync (
		.input_port(input_gray),
		.output_port(output_gray),
		.clock_port(output_clock_port),
		.reset_port(output_reset_port)
	);

	assign u_output_port = count + 1'h1 + 6'b0;
	assign next_input_count = next_count;
	assign input_count = count;
endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcCounter
////////////////////////////////////////////////////////////////////////////////
module CdcCounter (
	input logic increment,
	output logic [4:0] input_count,
	output logic [4:0] next_input_count,
	output logic [4:0] output_count,
	input logic input_clock_port,
	input logic input_reset_port,
	input logic output_clock_port,
	input logic output_reset_port
);

	logic [5:0] u_output_port;
	logic [4:0] next_count;
	logic [4:0] count;
	logic [4:0] input_gray;
	logic [4:0] output_gray;

	assign next_count = increment ? u_output_port[4:0] : count;
	always_ff @(posedge input_clock_port) count <= input_reset_port ? 5'h0 : next_count;
	always_ff @(posedge input_clock_port) input_gray <= input_reset_port ? 5'h0 : next_count ^ {next_count >> 1'h1};
	assign output_count = {output_gray[4], output_gray[4] ^ output_gray[3], output_gray[4] ^ output_gray[3] ^ output_gray[2], output_gray[4] ^ output_gray[3] ^ output_gray[2] ^ output_gray[1], output_gray[4] ^ output_gray[3] ^ output_gray[2] ^ output_gray[1] ^ output_gray[0]};

	CdcReg sync (
		.input_port(input_gray),
		.output_port(output_gray),
		.clock_port(output_clock_port),
		.reset_port(output_reset_port)
	);

	assign u_output_port = count + 1'h1 + 6'b0;
	assign next_input_count = next_count;
	assign input_count = count;
endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcReg
////////////////////////////////////////////////////////////////////////////////
module CdcReg (
	input logic [4:0] input_port,
	output logic [4:0] output_port,
	input logic clock_port,
	input logic reset_port
);

	logic [4:0] stage_1;
	logic [4:0] stage_2;
	logic [4:0] stage_3;

	always_ff @(posedge clock_port) stage_1 <= reset_port ? 5'h0 : input_port;
	always_ff @(posedge clock_port) stage_2 <= reset_port ? 5'h0 : stage_1;
	always_ff @(posedge clock_port) stage_3 <= reset_port ? 5'h0 : stage_2;

	assign output_port = stage_3;
endmodule


