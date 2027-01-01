////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	input logic apb_pwrite,
	input logic apb_psel,
	input logic apb_penable,
	output logic apb_pready,
	input logic [7:0] apb_pwdata,
	output logic [7:0] apb_prdata,
	input logic [7:0] apb_paddr,

	output logic first_pwrite,
	output logic first_psel,
	output logic first_penable,
	input logic first_pready,
	output logic [7:0] first_pwdata,
	input logic [7:0] first_prdata,
	output logic [7:0] first_paddr,

	output logic second_pwrite,
	output logic second_psel,
	output logic second_penable,
	input logic second_pready,
	output logic [7:0] second_pwdata,
	input logic [7:0] second_prdata,
	output logic [3:0] second_paddr,

	output logic decode_error
);

	ApbDecoder decoder (
		.input_port_pwrite(apb_pwrite),
		.input_port_psel(apb_psel),
		.input_port_penable(apb_penable),
		.input_port_pready(apb_pready),
		.input_port_pwdata(apb_pwdata),
		.input_port_prdata(apb_prdata),
		.input_port_paddr(apb_paddr),

		.decode_error(decode_error),
		.first_pwrite(first_pwrite),
		.first_psel(first_psel),
		.first_penable(first_penable),
		.first_pready(first_pready),
		.first_pwdata(first_pwdata),
		.first_prdata(first_prdata),
		.first_paddr(first_paddr),

		.second_pwrite(second_pwrite),
		.second_psel(second_psel),
		.second_penable(second_penable),
		.second_pready(second_pready),
		.second_pwdata(second_pwdata),
		.second_prdata(second_prdata),
		.second_paddr(second_paddr)
	);

endmodule


////////////////////////////////////////////////////////////////////////////////
// ApbDecoder
////////////////////////////////////////////////////////////////////////////////
module ApbDecoder (
	input logic input_port_pwrite,
	input logic input_port_psel,
	input logic input_port_penable,
	output logic input_port_pready,
	input logic [7:0] input_port_pwdata,
	output logic [7:0] input_port_prdata,
	input logic [7:0] input_port_paddr,

	output logic decode_error,
	output logic first_pwrite,
	output logic first_psel,
	output logic first_penable,
	input logic first_pready,
	output logic [7:0] first_pwdata,
	input logic [7:0] first_prdata,
	output logic [7:0] first_paddr,

	output logic second_pwrite,
	output logic second_psel,
	output logic second_penable,
	input logic second_pready,
	output logic [7:0] second_pwdata,
	input logic [7:0] second_prdata,
	output logic [3:0] second_paddr
);

	assign first_psel = input_port_psel & input_port_paddr[7:6] == 1'h0;
	assign second_psel = input_port_psel & input_port_paddr[7:4] == 3'h5;
	assign second_paddr = input_port_paddr[3:0];
	assign input_port_prdata = (input_port_paddr[7:6] == 1'h0 ? first_prdata : 8'b0) | (input_port_paddr[7:4] == 3'h5 ? second_prdata : 8'b0) | (input_port_paddr[7:6] == 1'h0 | input_port_paddr[7:4] == 3'h5 ? 8'b0 : 1'h0);
	assign input_port_pready = (input_port_paddr[7:6] == 1'h0 ? first_pready : 1'b0) | (input_port_paddr[7:4] == 3'h5 ? second_pready : 1'b0) | (input_port_paddr[7:6] == 1'h0 | input_port_paddr[7:4] == 3'h5 ? 1'b0 : 1'h1);
	assign decode_error = input_port_psel & input_port_penable &  ~ (input_port_paddr[7:6] == 1'h0 | input_port_paddr[7:4] == 3'h5);
	assign first_pwrite = input_port_pwrite;
	assign second_pwrite = input_port_pwrite;
	assign first_penable = input_port_penable;
	assign second_penable = input_port_penable;
	assign first_pwdata = input_port_pwdata;
	assign second_pwdata = input_port_pwdata;
	assign first_paddr = input_port_paddr;

endmodule


